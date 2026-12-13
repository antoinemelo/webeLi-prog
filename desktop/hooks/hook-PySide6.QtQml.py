# TEC uses Qt widgets. Keep the libraries required by WebEngine without adding
# separate QML application modules such as 3D, charts and graphs to the archive.
from PyInstaller.utils.hooks.qt import add_qt6_dependencies

hiddenimports, binaries, datas = add_qt6_dependencies(__file__)
