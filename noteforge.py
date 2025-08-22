#!/usr/bin/env python3
"""
NoteForge — Lightweight Markdown-style Note Manager (Tkinter + SQLite)

Requirements: Python 3.8+
Run: python noteforge.py

Features:
- Create / Edit / Delete notes (title, tags, body)
- Lightweight Markdown-like formatting in the preview (headings, bold, italic, inline code, code blocks)
- Search notes by title, tags, or body tokens
- Backlink detection using [[Note Title]] syntax
- Export notes to Markdown file
- SQLite persistence in notes.db
- No external dependencies
"""

from __future__ import annotations
import datetime as dt
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional
import tkinter as tk
from tkinter import  END, LEFT, RIGHT, X, Y, BOTH
from tkinter import ttk, messagebox, filedialog
import tkinter.font as tkfont

# ----------------- Config ----------------- #
APP_NAME = "NoteForge"
DB_FILE = Path(__file__).with_name("notes.db")


# ----------------- Domain ----------------- #
@dataclass
class Note:
    id: Optional[int]
    title: str
    tags: List[str]
    body: str
    created_at: str
    updated_at: str


# ----------------- Repository ----------------- #
class NoteRepo:
    def __init__(self, db_path: Path = DB_FILE):
        self.db_path = db_path
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL UNIQUE,
                tags TEXT,
                body TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        self.conn.commit()

    def add(self, note: Note) -> int:
        cur = self.conn.execute(
            "INSERT INTO notes (title, tags, body, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (note.title, ",".join(note.tags), note.body, note.created_at, note.updated_at),
        )
        self.conn.commit()
        return cur.lastrowid

    def update(self, note: Note) -> None:
        if note.id is None:
            raise ValueError("id required for update")
        self.conn.execute(
            "UPDATE notes SET title=?, tags=?, body=?, updated_at=? WHERE id=?",
            (note.title, ",".join(note.tags), note.body, note.updated_at, note.id),
        )
        self.conn.commit()

    def delete(self, note_id: int) -> None:
        self.conn.execute("DELETE FROM notes WHERE id=?", (note_id,))
        self.conn.commit()

    def get(self, note_id: int) -> Optional[Note]:
        cur = self.conn.execute("SELECT * FROM notes WHERE id=?", (note_id,))
        row = cur.fetchone()
        return self._row_to_note(row) if row else None

    def list_all(self) -> List[Note]:
        cur = self.conn.execute("SELECT * FROM notes ORDER BY updated_at DESC")
        return [self._row_to_note(r) for r in cur.fetchall()]

    def search(self, q: str) -> List[Note]:
        # simple token search across title, tags, body (case-insensitive)
        q = q.strip()
        if not q:
            return self.list_all()
        tokens = [t.lower() for t in re.split(r"\s+", q) if t]
        rows = self.conn.execute("SELECT * FROM notes").fetchall()
        res = []
        for r in rows:
            text = " ".join([r["title"] or "", r["tags"] or "", r["body"] or ""]).lower()
            if all(tok in text for tok in tokens):
                res.append(self._row_to_note(r))
        # sort by updated_at desc
        res.sort(key=lambda n: n.updated_at, reverse=True)
        return res

    def find_by_title(self, title: str) -> Optional[Note]:
        cur = self.conn.execute("SELECT * FROM notes WHERE title=?", (title,))
        row = cur.fetchone()
        return self._row_to_note(row) if row else None

    def _row_to_note(self, row: sqlite3.Row) -> Note:
        tags = [t for t in (row["tags"] or "").split(",") if t.strip()]
        return Note(
            id=int(row["id"]),
            title=row["title"],
            tags=tags,
            body=row["body"] or "",
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def close(self) -> None:
        self.conn.close()


# ----------------- Tiny Markdown -> Tkinter Tagging ----------------- #
class Formatter:
    """
    Applies simple markdown-like formatting to a Tkinter Text widget using tags:
    - Headings: lines starting with # (one or more) -> larger bold text
    - Bold: **bold**
    - Italic: *italic*
    - Inline code: `code`
    - Code blocks: ``` ... ```
    - Backlinks: [[Note Title]] -> highlighted
    """

    RE_CODEBLOCK = re.compile(r"```(.*?)```", re.S)
    RE_HEADING = re.compile(r"^(#{1,6})\s*(.+)$", re.M)
    RE_BOLD = re.compile(r"\*\*(.+?)\*\*")
    RE_ITALIC = re.compile(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)")
    RE_INLINE_CODE = re.compile(r"`([^`]+)`")
    RE_BACKLINK = re.compile(r"\[\[([^\]]+)\]\]")

    def __init__(self, text_widget: tk.Text):
        self.text = text_widget
        # configure tags (fonts/colors)
        default_font = tkfont.nametofont("TkDefaultFont")
        bold_font = default_font.copy()
        bold_font.configure(weight="bold")
        code_font = tkfont.Font(family="Courier", size=max(9, default_font.cget("size") - 1))

        self.text.tag_configure("heading1", font=(default_font.cget("family"), default_font.cget("size") + 4, "bold"))
        self.text.tag_configure("heading2", font=(default_font.cget("family"), default_font.cget("size") + 2, "bold"))
        self.text.tag_configure("bold", font=bold_font)
        self.text.tag_configure("italic", font=(default_font.cget("family"), default_font.cget("size"), "italic"))
        self.text.tag_configure("code", font=code_font, background="#f5f5f5")
        self.text.tag_configure("codeblock", font=code_font, background="#f1f1f1")
        self.text.tag_configure("backlink", foreground="#0a66c2", underline=1)

    def apply(self, body: str, backlink_titles: List[str] = None) -> None:
        """Clear text widget and insert body with tags applied."""
        self.text.configure(state="normal")
        self.text.delete("1.0", END)
        self.text.insert("1.0", body)
        full = self.text.get("1.0", END)
        # apply code blocks first (they override other formatting inside)
        for m in self.RE_CODEBLOCK.finditer(full):
            start_idx = self._index_from_pos(m.start())
            end_idx = self._index_from_pos(m.end())
            self.text.tag_add("codeblock", start_idx, end_idx)

        # headings
        for m in self.RE_HEADING.finditer(full):
            level = len(m.group(1))
            tag = "heading1" if level == 1 else "heading2"
            self.text.tag_add(tag, self._index_from_pos(m.start()), self._index_from_pos(m.end()))

        # bold
        for m in self.RE_BOLD.finditer(full):
            self.text.tag_add("bold", self._index_from_pos(m.start()), self._index_from_pos(m.end()))

        # italic
        for m in self.RE_ITALIC.finditer(full):
            self.text.tag_add("italic", self._index_from_pos(m.start()), self._index_from_pos(m.end()))

        # inline code
        for m in self.RE_INLINE_CODE.finditer(full):
            self.text.tag_add("code", self._index_from_pos(m.start()), self._index_from_pos(m.end()))

        # backlinks
        for m in self.RE_BACKLINK.finditer(full):
            title = m.group(1)
            self.text.tag_add("backlink", self._index_from_pos(m.start()), self._index_from_pos(m.end()))

        # optionally, highlight backlinks that refer to known notes
        if backlink_titles:
            for title in backlink_titles:
                for match in re.finditer(re.escape(f"[[{title}]]"), full):
                    self.text.tag_add("backlink", self._index_from_pos(match.start()), self._index_from_pos(match.end()))

        self.text.configure(state="disabled")

    def _index_from_pos(self, pos: int) -> str:
        # Tkinter text index is "line.char", convert character pos to index
        return f"1.0 + {pos} chars"


# ----------------- GUI ----------------- #
class NoteForgeApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(APP_NAME)
        self.repo = NoteRepo()
        self._build_ui()
        self._refresh_notes()
        self._bind_shortcuts()

    def _build_ui(self):
        root = self.root
        root.geometry("1000x620")
        main = ttk.Frame(root, padding=8)
        main.pack(fill=BOTH, expand=True)

        # Left: notes list + search
        left = ttk.Frame(main, width=300)
        left.pack(side=LEFT, fill=Y, padx=(0,8))

        ttk.Label(left, text="Search").pack(anchor="w")
        self.search_var = tk.StringVar()
        search_entry = ttk.Entry(left, textvariable=self.search_var)
        search_entry.pack(fill=X, pady=(0,6))
        search_entry.bind("<Return>", lambda e: self._on_search())

        ttk.Button(left, text="Search", command=self._on_search).pack(fill=X)
        ttk.Button(left, text="New Note", command=self._on_new).pack(fill=X, pady=(6,0))
        ttk.Button(left, text="Export", command=self._on_export).pack(fill=X, pady=(6,0))
        ttk.Button(left, text="Delete", command=self._on_delete).pack(fill=X, pady=(6,0))

        # Notes list
        self.listbox = tk.Listbox(left, width=40, activestyle="dotbox")
        self.listbox.pack(fill=Y, expand=True, pady=(8,0))
        self.listbox.bind("<<ListboxSelect>>", lambda e: self._on_select())

        # Right: editor + preview
        right = ttk.Frame(main)
        right.pack(side=RIGHT, fill=BOTH, expand=True)

        # Title and tags area
        meta = ttk.Frame(right)
        meta.pack(fill=X, pady=(0,6))
        ttk.Label(meta, text="Title:").pack(side=LEFT)
        self.title_var = tk.StringVar()
        ttk.Entry(meta, textvariable=self.title_var, width=40).pack(side=LEFT, padx=(6,10))
        ttk.Label(meta, text="Tags (comma separated):").pack(side=LEFT)
        self.tags_var = tk.StringVar()
        ttk.Entry(meta, textvariable=self.tags_var, width=25).pack(side=LEFT, padx=(6,0))

        # Editor and preview split
        panes = ttk.PanedWindow(right, orient=tk.HORIZONTAL)
        panes.pack(fill=BOTH, expand=True)

        # Editor
        editor_frame = ttk.Frame(panes)
        panes.add(editor_frame, weight=1)
        ttk.Label(editor_frame, text="Body (Markdown-style)").pack(anchor="w")
        self.body_text = tk.Text(editor_frame, wrap="word")
        self.body_text.pack(fill=BOTH, expand=True)

        # Preview
        preview_frame = ttk.Frame(panes, width=360)
        panes.add(preview_frame, weight=0)
        ttk.Label(preview_frame, text="Preview").pack(anchor="w")
        self.preview = tk.Text(preview_frame, wrap="word", state="disabled", width=40)
        self.preview.pack(fill=BOTH, expand=True)
        self.formatter = Formatter(self.preview)

        # Bottom buttons
        buttons = ttk.Frame(right)
        buttons.pack(fill=X, pady=(6,0))
        ttk.Button(buttons, text="Save", command=self._on_save).pack(side=LEFT)
        ttk.Button(buttons, text="Refresh Preview", command=self._apply_preview).pack(side=LEFT, padx=(6,0))
        ttk.Button(buttons, text="Find Backlinks", command=self._show_backlinks).pack(side=LEFT, padx=(6,0))

    def _bind_shortcuts(self):
        self.root.bind("<Control-s>", lambda e: self._on_save())
        self.root.bind("<Control-f>", lambda e: self._on_search())

    def _refresh_notes(self, notes: Optional[List[Note]] = None):
        if notes is None:
            notes = self.repo.list_all()
        self.notes = notes
        self.listbox.delete(0, END)
        for n in notes:
            tags_str = f" [{', '.join(n.tags)}]" if n.tags else ""
            display = f"{n.title}{tags_str}  ({n.updated_at.split('T')[0]})"
            self.listbox.insert(END, display)
        # clear editor
        self._clear_editor()

    def _on_search(self):
        q = self.search_var.get().strip()
        results = self.repo.search(q)
        self._refresh_notes(results)

    def _on_new(self):
        self.current_id = None
        self.title_var.set("")
        self.tags_var.set("")
        self.body_text.delete("1.0", END)
        self.preview.configure(state="normal")
        self.preview.delete("1.0", END)
        self.preview.configure(state="disabled")

    def _on_select(self):
        sel = self.listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        note = self.notes[idx]
        self.current_id = note.id
        self.title_var.set(note.title)
        self.tags_var.set(",".join(note.tags))
        self.body_text.delete("1.0", END)
        self.body_text.insert("1.0", note.body)
        self._apply_preview()

    def _on_save(self):
        title = self.title_var.get().strip()
        if not title:
            messagebox.showerror(APP_NAME, "Title is required.")
            return
        tags = [t.strip() for t in self.tags_var.get().split(",") if t.strip()]
        body = self.body_text.get("1.0", END).rstrip("\n")
        now = dt.datetime.utcnow().isoformat()
        if getattr(self, "current_id", None):
            note = Note(id=self.current_id, title=title, tags=tags, body=body, created_at=now, updated_at=now)
            try:
                # ensure title unique or allow title change
                self.repo.update(note)
                messagebox.showinfo(APP_NAME, "Updated note.")
            except sqlite3.IntegrityError:
                messagebox.showerror(APP_NAME, "Note title must be unique.")
                return
        else:
            note = Note(id=None, title=title, tags=tags, body=body, created_at=now, updated_at=now)
            try:
                nid = self.repo.add(note)
                self.current_id = nid
                messagebox.showinfo(APP_NAME, "Saved new note.")
            except sqlite3.IntegrityError:
                messagebox.showerror(APP_NAME, "Note title must be unique.")
                return
        self._refresh_notes()

    def _on_delete(self):
        sel = self.listbox.curselection()
        if not sel:
            messagebox.showinfo(APP_NAME, "Select a note to delete.")
            return
        idx = sel[0]
        note = self.notes[idx]
        if messagebox.askyesno(APP_NAME, f"Delete note '{note.title}'?"):
            self.repo.delete(note.id)
            self._refresh_notes()

    def _apply_preview(self):
        body = self.body_text.get("1.0", END)
        # find existing note titles for backlink highlight
        existing = [n.title for n in self.repo.list_all()]
        self.formatter.apply(body, backlink_titles=existing)

    def _show_backlinks(self):
        # find notes that reference the current note title
        title = self.title_var.get().strip()
        if not title:
            messagebox.showinfo(APP_NAME, "Enter a title to find backlinks.")
            return
        backlinks = []
        rows = self.repo.list_all()
        pattern = re.compile(r"\[\[" + re.escape(title) + r"\]\]")
        for r in rows:
            if pattern.search(r.body):
                backlinks.append(r.title)
        if backlinks:
            messagebox.showinfo("Backlinks", "Notes linking to this title:\n\n" + "\n".join(backlinks))
        else:
            messagebox.showinfo("Backlinks", "No backlinks found.")

    def _on_export(self):
        sel = self.listbox.curselection()
        if not sel:
            messagebox.showinfo(APP_NAME, "Select a note to export.")
            return
        idx = sel[0]
        note = self.notes[idx]
        path = filedialog.asksaveasfilename(defaultextension=".md", filetypes=[("Markdown", "*.md")], initialfile=f"{note.title}.md")
        if not path:
            return
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(f"# {note.title}\n\n")
            if note.tags:
                fh.write("Tags: " + ", ".join(note.tags) + "\n\n")
            fh.write(note.body)
        messagebox.showinfo(APP_NAME, f"Exported to {path}")

    def _clear_editor(self):
        self.current_id = None
        self.title_var.set("")
        self.tags_var.set("")
        self.body_text.delete("1.0", END)
        self.preview.configure(state="normal")
        self.preview.delete("1.0", END)
        self.preview.configure(state="disabled")


# ----------------- Bootstrap with sample data ----------------- #
def seed_sample(repo: NoteRepo):
    if repo.list_all():
        return
    now = dt.datetime.utcnow().isoformat()
    sample_notes = [
        Note(None, "Welcome", ["getting-started"], "Welcome to **NoteForge**!\n\nUse [[Welcome]] to link to this note.\n\n# Tips\n- Press Ctrl+S to save.\n- Use `[[Note Title]]` to create backlinks.\n\n```python\nprint('hello')\n```", now, now),
        Note(None, "Ideas", ["brainstorm"], "Capture ideas here. Try linking to [[Welcome]] and [[Project X]].", now, now),
        Note(None, "Project X", ["project"], "Project X notes go here.\n\nSee [[Ideas]] for brainstorms.", now, now),
    ]
    for n in sample_notes:
        try:
            repo.add(n)
        except sqlite3.IntegrityError:
            pass


# ----------------- Entry point ----------------- #
def main():
    root = tk.Tk()
    app = NoteForgeApp(root)
    seed_sample(app.repo)
    app._refresh_notes()
    root.mainloop()
    app.repo.close()


if __name__ == "__main__":
    main()
