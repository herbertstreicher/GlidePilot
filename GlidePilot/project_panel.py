"""Review local project records while sharing is off."""
import tkinter as tk
from tkinter import messagebox, simpledialog

import local_flags
import project_memory as memory
from pilot_ui import BG, PANEL, LIGHT, MUTED, MINT, WARN, INNER, PAD, Button, font, label


class ProjectPanel:
    def __init__(self, owner):
        self.owner = owner
        self.items = []
        p = self.frame = tk.Frame(owner.frame, bg=BG)
        Button(p, 'Back', owner.review_memory, 34, 34, icon='back', style='icon').place(x=PAD, y=15)
        label(p, 'Project memory', 19, LIGHT, True).place(x=PAD+48, y=19)
        self.enable = Button(p, 'Use project memory', lambda: self.toggle(memory.SWITCH), tail='switch')
        self.enable.place(x=PAD, y=58)
        self.auto = Button(p, 'Remember automatically', lambda: self.toggle(memory.PAUSED), tail='switch')
        self.auto.place(x=PAD, y=104)
        self.hint = label(p, 'Requires task memory. Live shares selected notes with OpenAI. '
                          'Automatic updates save project details from speech and tasks on this Mac.',
                          12, MUTED, wraplength=INNER)
        self.hint.place(x=PAD, y=151, width=INNER, height=54)
        self.status = label(p, '', 12, MINT, True)
        self.status.place(x=PAD, y=208, width=INNER)
        box = tk.Frame(p, bg=PANEL)
        box.place(x=PAD, y=230, width=INNER, height=99)
        self.listing = tk.Listbox(box, exportselection=False, font=font(13), bg=PANEL, fg=LIGHT,
                                  selectbackground=MINT, selectforeground=BG, bd=0)
        scroll = tk.Scrollbar(box, command=self.listing.yview, takefocus=False)
        self.listing.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.listing.pack(fill='both', expand=True)
        self.listing.bind('<<ListboxSelect>>', self.show)
        self.detail = tk.Text(p, font=font(13), bg=BG, fg=LIGHT, wrap='word', state='disabled',
                              highlightthickness=0, bd=0)
        self.detail.place(x=PAD, y=336, width=INNER, height=94)
        self.detail.bind('<Tab>', lambda event: self.edit.focus_set() or 'break')
        self.edit = Button(p, 'Edit note', lambda: self.change('edit'), 170, style='secondary')
        self.edit.place(x=PAD, y=440)
        Button(p, 'Delete note', lambda: self.change('delete'), 170, style='secondary').place(x=PAD+180, y=440)
        Button(p, 'Forget project', lambda: self.change('forget'), 170, style='secondary').place(x=PAD, y=488)
        Button(p, 'Clear projects', lambda: self.change('clear'), 170, style='secondary').place(x=PAD+180, y=488)

    def open(self):
        if self.owner.stop:
            return
        self.owner.switch(self.frame)
        self.refresh()
        self.enable.focus_set()

    def hide(self):
        self.items = []
        self.listing.delete(0, 'end')
        self.show()

    def refresh(self):
        self.hide()
        enabled = local_flags.enabled(memory.SWITCH)
        self.enable.effect(on=enabled)
        self.auto.effect(on=not local_flags.enabled(memory.PAUSED))
        try:
            if memory.FILE.exists():
                with memory.database() as db:
                    self.items = memory.rows(db)
        except memory.ERRORS:
            self.status.configure(text='Unable to open project memory.', fg=WARN)
            return
        for row in self.items:
            self.listing.insert('end', f"{row['project']}  ·  {row['kind']}  ·  {row['topic']}")
        if self.items:
            self.listing.selection_set(0)
        self.show()
        state = 'Off' if not (enabled and self.owner.remember.get()) else (
            'Automatic' if self.auto.on else 'Read only')
        self.status.configure(text=f'{state}  ·  {len(self.items)} notes  ·  Newest first', fg=MINT)

    def show(self, event=None):
        selection = self.listing.curselection()
        self.detail.configure(state='normal')
        self.detail.delete('1.0', 'end')
        if selection:
            row = self.items[selection[0]]
            self.detail.insert('1.0', f"{row['project']} · {row['topic']} · {row['kind']}\n"
                               f"{row['stamp'][:16].replace('T',' ')} · {row['source']}\n{row['note']}")
        self.detail.configure(state='disabled')

    def toggle(self, flag):
        if self.owner.stop or self.owner.page is not self.frame:
            return
        try:
            local_flags.save(flag, not local_flags.enabled(flag))
            self.refresh()
        except OSError:
            self.status.configure(text='Could not save project preference.', fg=WARN)

    def change(self, operation):
        if self.owner.stop or self.owner.page is not self.frame:
            return
        selection = self.listing.curselection()
        if not selection:
            return
        row = self.items[selection[0]]
        try:
            if operation == 'edit':
                note = simpledialog.askstring('Edit project note', 'Summary (up to 320 characters)',
                                              initialvalue=row['note'], parent=self.owner.win)
                if note is None:
                    return
                memory.change(row['id'], operation, note)
            else:
                target = {'delete': 'this note', 'forget': 'all notes for ' + row['project'],
                          'clear': 'all project notes'}[operation]
                if not messagebox.askyesno('Delete project memory?', f'Permanently delete {target} '
                                           'and earlier versions? Task notes and logs are separate.',
                                           parent=self.owner.win, default='no'):
                    return
                if operation == 'clear':
                    memory.clear()
                else:
                    memory.change(row['id'], operation)
            self.refresh()
        except memory.ERRORS:
            self.status.configure(text='Change failed. Check the text or reopen Projects.', fg=WARN)
