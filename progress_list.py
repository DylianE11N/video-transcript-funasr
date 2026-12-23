import tkinter as tk
from tkinter import ttk, font

class ProgressList(ttk.Frame):
    """Virtualized, multi-select queue with progress painted beneath row text."""
    ROW = 30
    def __init__(self, parent):
        super().__init__(parent)
        self.rows = {}
        self.order = []
        self.selected = set()
        self.anchor = None
        self.redraw_pending = False
        self.header = tk.Canvas(self, height=27, highlightthickness=0, bg='#f2f2f2')
        self.header.pack(fill='x', side='top')
        self.scroll = ttk.Scrollbar(self, orient='vertical')
        self.scroll.pack(side='right', fill='y')
        self.canvas = tk.Canvas(self, bg='white', highlightthickness=1, highlightbackground='#c8c8c8', yscrollcommand=self.scroll.set, takefocus=1)
        self.canvas.pack(side='left', fill='both', expand=True)
        self.scroll.config(command=self.yview)
        self.font = font.nametofont('TkDefaultFont')
        self.canvas.bind('<Configure>', lambda e: self.schedule())
        self.canvas.bind('<Button-1>', self.click)
        self.canvas.bind('<MouseWheel>', self.wheel)
        self.canvas.bind('<Button-4>', lambda e: self.yview('scroll', -3, 'units'))
        self.canvas.bind('<Button-5>', lambda e: self.yview('scroll', 3, 'units'))
        self.canvas.bind('<Control-a>', self.select_all)
        self.header.bind('<Configure>', lambda e: self.schedule())

    def drop_target_register(self, *args):
        self.canvas.drop_target_register(*args)
    def dnd_bind(self, *args):
        self.canvas.dnd_bind(*args)
    def get_children(self):
        return tuple(self.order)
    def selection(self):
        return tuple(k for k in self.order if k in self.selected)
    def insert(self, parent, position, iid, values):
        self.rows[iid] = dict(status=values[0], path=values[1], percent=0, done=0, total=1, phase='waiting')
        self.order.append(iid)
        self.schedule()
    def delete(self, *ids):
        ids = set(ids)
        for key in ids:
            self.rows.pop(key, None)
        self.order = [key for key in self.order if key not in ids]
        self.selected.difference_update(ids)
        self.schedule()
    def set(self, key, column, value):
        self.rows[key][column] = value
        self.schedule()
    def update_row(self, key, **values):
        if key in self.rows:
            row = self.rows[key]
            phase = values.get('phase', row['phase'])
            if phase != row['phase'] and phase not in ('failed', 'cancelled'):
                row['_last_percent'] = None
            if values.get('percent') is not None:
                row['_last_percent'] = values['percent']
            if phase in ('failed', 'cancelled') and row['percent'] is None:
                values.setdefault('percent', row.get('_last_percent'))
            row.update(values)
            self.schedule()
    def yview(self, *args):
        self.canvas.yview(*args)
        self.schedule()
    def wheel(self, event):
        self.yview('scroll', -int(event.delta / 120) * 3, 'units')
        return 'break'
    def see(self, key):
        if key in self.rows and self.order:
            idx = self.order.index(key)
            top = self.canvas.canvasy(0)
            height = self.canvas.winfo_height()
            if idx * self.ROW < top or (idx + 1) * self.ROW > top + height:
                self.canvas.yview_moveto(idx / len(self.order))
            self.schedule()
    def select_all(self, event=None):
        self.selected = set(self.order)
        self.schedule()
        return 'break'
    def click(self, event):
        self.canvas.focus_set()
        idx = int(self.canvas.canvasy(event.y) // self.ROW)
        if not 0 <= idx < len(self.order):
            return
        key = self.order[idx]
        if event.state & 0x0001 and self.anchor in self.order:
            start = self.order.index(self.anchor)
            chosen = set(self.order[min(start, idx):max(start, idx) + 1])
            self.selected = self.selected | chosen if event.state & 0x0004 else chosen
        elif event.state & 0x0004:
            if key in self.selected: self.selected.remove(key)
            else: self.selected.add(key)
            self.anchor = key
        else:
            self.selected = {key}
            self.anchor = key
        self.schedule()
    def schedule(self):
        if not self.redraw_pending:
            self.redraw_pending = True
            self.after_idle(self.draw)
    def shorten(self, value, width):
        value = str(value)
        if self.font.measure(value) <= width: return value
        left, right = 0, len(value)
        while left < right:
            mid = (left + right + 1) // 2
            if self.font.measure(value[:mid] + '…') <= width: left = mid
            else: right = mid - 1
        return value[:left] + '…'
    def draw(self):
        self.redraw_pending = False
        c = self.canvas
        w = max(c.winfo_width(), 300)
        self.header.delete('all')
        for x, label in [(8, '状态'), (126, '文件路径'), (w-140, '进度'), (w-65, '阶段')]:
            self.header.create_text(x, 14, text=label, anchor='w', font=self.font)
        c.configure(scrollregion=(0, 0, w, max(len(self.order)*self.ROW, c.winfo_height())))
        c.delete('all')
        first = max(0, int(c.canvasy(0) // self.ROW))
        last = min(len(self.order), int(c.canvasy(c.winfo_height()) // self.ROW)+2)
        for index in range(first, last):
            key = self.order[index]; row = self.rows[key]; y = index*self.ROW
            bg = '#e3efff' if key in self.selected else ('#fafafa' if index % 2 else 'white')
            c.create_rectangle(0,y,w,y+self.ROW, fill=bg, outline='')
            phase, pct = row['phase'], row['percent']
            if phase in ('failed', 'cancelled'):
                c.create_rectangle(0,y,w,y+self.ROW,fill='#ffdddd' if phase == 'failed' else '#eeeeee',outline='')
            elif phase == 'complete':
                c.create_rectangle(0,y,w,y+self.ROW,fill='#d8efde',outline='')
            elif phase in ('transcribe','organize') and pct is not None and pct > 0:
                c.create_rectangle(0,y,w*min(100,max(0,pct))/100,y+self.ROW,fill='#ccecd6' if phase == 'transcribe' else '#fff0b7',outline='')
            if key in self.selected:
                c.create_rectangle(1,y+1,w-2,y+self.ROW-1,outline='#377bd0',width=2)
            c.create_line(0,y+self.ROW,w,y+self.ROW,fill='#ededed')
            c.create_text(8,y+15,text=self.shorten(row['status'],110),anchor='w',font=self.font)
            c.create_text(126,y+15,text=self.shorten(row['path'],max(20,w-275)),anchor='w',font=self.font)
            c.create_text(w-140,y+15,text='—' if pct is None else f'{int(pct)}%',anchor='w',font=self.font)
            c.create_text(w-65,y+15,text=f"{row['done']}/{row['total']}",anchor='w',font=self.font)
