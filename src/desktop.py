"""Windows desktop entry point."""
import sys

from PySide6.QtWidgets import QApplication
from ui.window import Window


if __name__ == "__main__":
    app = QApplication(sys.argv)
    if "--check" in sys.argv:
        window = Window(scan=False)
        sys.exit(0)
    window = Window()
    window.show()
    if sys.argv[1:]:
        window.process_files(sys.argv[1:])
    sys.exit(app.exec())
