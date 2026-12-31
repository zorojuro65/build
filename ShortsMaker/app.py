import sys, os, json, shutil
if sys.stdout is None: sys.stdout = sys.stderr = open(os.devnull, "w")
from pathlib import Path
from PySide6.QtCore import QThread, Signal, Qt, QUrl
from PySide6.QtWidgets import *
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
from PySide6.QtMultimediaWidgets import QVideoWidget
import core, editor

def save(folder, data):
    (folder / "project.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

def load(folder):
    return json.loads((folder / "project.json").read_text(encoding="utf-8"))

class Job(QThread):
    log = Signal(str); done = Signal()
    def __init__(self, fn): super().__init__(); self.fn = fn
    def run(self):
        try: self.fn(self.log.emit); self.log.emit("Finished")
        except Exception as e: self.log.emit(f"ERROR: {e}")
        self.done.emit()

class Main(QWidget):
    def __init__(self):
        super().__init__(); self.setWindowTitle("AI Shorts Maker"); self.resize(1200, 760)
        row = QHBoxLayout(self); left, mid, right = QVBoxLayout(), QVBoxLayout(), QVBoxLayout()
        for col, s in ((left, 3), (mid, 4), (right, 3)): row.addLayout(col, s)
        def add(col, w, label=None):
            if label: col.addWidget(QLabel(label))
            col.addWidget(w); return w
        def button(col, text, fn):
            b = add(col, QPushButton(text)); b.clicked.connect(fn); return b
        self.urls = add(left, QPlainTextEdit(), "YouTube links (one per line)")
        self.lang = add(left, QComboBox(), "Caption language")
        self.lang.addItems("original English Hindi Marathi Spanish French German Portuguese Arabic Bengali Tamil Telugu Japanese Korean Chinese Russian Indonesian".split())
        self.lang.setEditable(True)
        self.count = add(left, QSpinBox(), "Number of shorts (0 = all found)"); self.count.setMaximum(9999); self.count.setValue(5)
        self.uhd = add(left, QCheckBox("4K export (slower)"))
        self.go = button(left, "Generate Shorts", self.generate)
        self.projects = add(left, QListWidget(), "Projects")
        self.clips = add(mid, QListWidget(), "Shorts")
        self.video = QVideoWidget(); mid.addWidget(self.video, 3)
        self.player, self.sound = QMediaPlayer(), QAudioOutput()
        self.player.setVideoOutput(self.video); self.player.setAudioOutput(self.sound)
        button(mid, "Play / Pause", lambda: self.player.pause() if self.player.isPlaying() else self.player.play())
        self.info = add(right, QPlainTextEdit(), "Hook, title, hashtags"); self.info.setReadOnly(True)
        self.prompt = add(right, QLineEdit(), "AI editing assistant")
        self.prompt.setPlaceholderText("make gameplay bigger and add zoom")
        self.prompt.returnPressed.connect(self.edit)
        self.apply = button(right, "Apply edit", self.edit)
        self.undo_b = button(right, "Undo", self.undo)
        button(right, "Export selected", lambda: self.export(False))
        button(right, "Export all", lambda: self.export(True))
        button(right, "Open music folder", lambda: os.startfile(core.HOME / "music"))
        self.logbox = add(right, QPlainTextEdit(), "Activity"); self.logbox.setReadOnly(True)
        self.projects.currentTextChanged.connect(self.open_project)
        self.clips.currentRowChanged.connect(self.show_clip)
        self.folder, self.job = None, None
        self.refresh()

    def refresh(self):
        self.projects.clear()
        self.projects.addItems([p.parent.name for p in (core.HOME / "projects").glob("*/project.json")])

    def start(self, fn):
        if self.job and self.job.isRunning(): return
        self.player.setSource(QUrl())
        for b in (self.go, self.apply, self.undo_b): b.setEnabled(False)
        self.job = Job(fn); self.job.log.connect(self.logbox.appendPlainText)
        self.job.done.connect(self.finished); self.job.start()

    def finished(self):
        for b in (self.go, self.apply, self.undo_b): b.setEnabled(True)
        row = self.clips.currentRow(); name = self.folder.name if self.folder else ""
        self.refresh()
        for item in self.projects.findItems(name, Qt.MatchExactly): self.projects.setCurrentItem(item)
        self.clips.setCurrentRow(max(row, 0))

    def generate(self):
        urls = [u.strip() for u in self.urls.toPlainText().splitlines() if u.strip()]
        count, uhd, lang = self.count.value(), self.uhd.isChecked(), self.lang.currentText()
        def work(log):
            for url in urls:
                try:
                    folder, title = core.download(url, 2160 if uhd else 1080, log)
                    src = next(folder.glob("source.*"))
                    segs, _ = core.transcribe(src, log)
                    data = {"title": title, "uhd": uhd, "segs": segs, "clips": []}
                    for i, c in enumerate(core.highlights(src, segs, count, log)):
                        spec = dict(core.new_spec(c), lang=lang)
                        name = f"clip_{i + 1:02}"
                        core.render(folder, spec, segs, name, uhd, log)
                        data["clips"].append({"name": name, "spec": spec, "history": []})
                        save(folder, data)
                    if not data["clips"]: log("No 30s+ speech sections found.")
                except Exception as e: log(f"ERROR on {url}: {e}")
        if urls: self.start(work)

    def open_project(self, name):
        if not name: return
        self.folder = core.HOME / "projects" / name
        self.data = load(self.folder); self.clips.clear()
        self.clips.addItems([f"{c['name']}: {c['spec']['title']}" for c in self.data["clips"]])

    def show_clip(self, i):
        if i < 0: return
        c = self.data["clips"][i]; s = c["spec"]
        self.info.setPlainText(f"{s['hook']}\n\n{s['title']}\n\n{s['hashtags']}")
        self.player.setSource(QUrl.fromLocalFile(str(self.folder / f"{c['name']}.mp4")))
        self.player.play()

    def change(self, make):
        i = self.clips.currentRow()
        if i < 0: return
        folder, data = self.folder, self.data
        def work(log):
            c = data["clips"][i]
            spec, history = make(c)
            core.render(folder, spec, data["segs"], c["name"], data["uhd"], log)
            c.update(spec=spec, history=history); save(folder, data)
        self.start(work)

    def edit(self):
        text = self.prompt.text()
        if text: self.change(lambda c: (editor.apply(c["spec"], text), c["history"] + [c["spec"]]))

    def undo(self):
        def back(c):
            if not c["history"]: raise ValueError("Nothing to undo")
            return c["history"][-1], c["history"][:-1]
        self.change(back)

    def export(self, everything):
        i = self.clips.currentRow()
        if i < 0 or (self.job and self.job.isRunning()): return
        out = QFileDialog.getExistingDirectory(self, "Export to")
        if not out: return
        for c in (self.data["clips"] if everything else [self.data["clips"][i]]):
            shutil.copy(self.folder / f"{c['name']}.mp4", Path(out) / f"{self.folder.name}_{c['name']}.mp4")
        self.logbox.appendPlainText("Exported to " + out)

app = QApplication(sys.argv); app.setStyle("Fusion")
app.setStyleSheet("""QWidget{background:#121218;color:#eee;font:10pt 'Segoe UI'}
QPlainTextEdit,QLineEdit,QListWidget,QComboBox,QSpinBox{background:#1c1c26;border:1px solid #2e2e3e;border-radius:8px;padding:5px}
QPushButton{background:#7c5cff;border-radius:8px;padding:8px;font-weight:600}QPushButton:disabled{background:#3a3a4a}
QListWidget::item:selected{background:#7c5cff}""")
w = Main(); w.show(); sys.exit(app.exec())
