"""Gestion des documents du Finder et des fenêtres Cocoa de TECd."""
import logging
import os
import subprocess
import sys
import threading


def listen(window, open_document, close_session=None):
    import AppKit
    import WebKit
    import objc
    import webview
    from PyObjCTools import AppHelper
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

    if close_session:
        class TECAppDelegate(BrowserView.AppDelegate):
            def applicationShouldTerminate_(self, app):
                if getattr(self, "_waiting_for_update", False):
                    return AppKit.NSTerminateCancel
                reply = objc.super(TECAppDelegate, self).applicationShouldTerminate_(app)
                if reply != AppKit.NSTerminateNow:
                    return reply

                def retry():
                    self._waiting_for_update = False
                    if len(BrowserView.instances) == 1:
                        next(iter(BrowserView.instances.values())).window.performClose_(None)
                    else:
                        app.terminate_(None)

                # AppKit exits without unwinding main(). Release the workspace here,
                # leaving the event loop running if an installation is in progress.
                try:
                    if not close_session(lambda: AppHelper.callAfter(retry)):
                        self._waiting_for_update = True
                        return AppKit.NSTerminateCancel
                except (OSError, ValueError):
                    logging.exception("Impossible de terminer l’enregistrement de la session TECd")
                return reply

        BrowserView.AppDelegate = TECAppDelegate

    class TECWindowDelegate(BrowserView.WindowDelegate):
        def windowShouldClose_(self, native):
            if len(BrowserView.instances) != 1:
                return objc.super(TECWindowDelegate, self).windowShouldClose_(native)
            if getattr(self, "_pending_close", None):
                return False
            request = self._pending_close = object()

            def finish(message=None, error=None):
                if self._pending_close is not request or not BrowserView.get_instance("window", native):
                    return
                self._pending_close = None
                if message or error:
                    alert = AppKit.NSAlert.alloc().init()
                    alert.setMessageText_("La sauvegarde des derniers changements n’a pas pu être confirmée.")
                    alert.setInformativeText_(str(message or error.localizedDescription()))
                    alert.addButtonWithTitle_("Revenir à TECd")
                    alert.addButtonWithTitle_("Quitter quand même")
                    if alert.runModal() == AppKit.NSAlertFirstButtonReturn:
                        return
                if len(BrowserView.instances) == 1:
                    BrowserView.app.terminate_(native)
                else:
                    native.performClose_(None)

            # Keep WebKit alive until the workspace acknowledges the last edit.
            # A stalled page must still let the user quit through the close button.
            view = BrowserView.get_instance('window', native).webview
            AppHelper.callLater(10, finish, "La page ne répond pas.")
            view.callAsyncJavaScript_arguments_inFrame_inContentWorld_completionHandler_(
                "return (await window.tecSaveBeforeClose?.()) || ''", {}, None,
                WebKit.WKContentWorld.pageWorld(), finish)
            return False

    BrowserView.WindowDelegate = TECWindowDelegate

