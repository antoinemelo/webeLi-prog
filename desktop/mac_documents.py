"""Réception des documents transmis par le Finder au délégué Cocoa de TECd."""
import os
import subprocess
import sys
import threading


def listen(window, open_document):
    import AppKit
    import objc
    import webview
    from webview.platforms.cocoa import BrowserView

    def receive(self, app, paths):
        def open_files():
            for path in paths:
                try:
                    if open_document is None:
                        subprocess.Popen([sys.executable, "--", path],
                                         env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))
                        continue
                    url = open_document(path)
                    if url:
                        # The initial Finder event can arrive before the first page is visible.
                        if not window.events.loaded.is_set():
                            window.load_url(url)
                        else:
                            webview.create_window("TECd", url, width=1100, height=760, text_select=True)
                    else:
                        window.show()
                except (OSError, ValueError) as exc:
                    window.create_confirmation_dialog("TECd", str(exc))
        paths = [str(path) for path in paths]
        threading.Thread(target=open_files, daemon=True).start()
        app.replyToOpenOrPrint_(AppKit.NSApplicationDelegateReplySuccess)

    method = objc.selector(receive, selector=b"application:openFiles:", signature=b"v@:@@")
    objc.classAddMethods(BrowserView.AppDelegate, [method])

