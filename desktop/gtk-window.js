// System WebKit window for Debian desktops configured with GNOME Web.
imports.gi.versions.Gtk = '3.0';
try { imports.gi.versions.WebKit2 = '4.1'; imports.gi.WebKit2; }
catch { imports.gi.versions.WebKit2 = '4.0'; }
const {Gtk, WebKit2, GLib, Gio} = imports.gi;
GLib.set_prgname('li.webe.tecd');
Gtk.init(null);
const window = new Gtk.Window({title: 'TECd', default_width: 1100, default_height: 760});
const view = new WebKit2.WebView();
view.get_context().connect('download-started', (_context, download) => {
  download.connect('decide-destination', (_download, name) => {
    const chooser = new Gtk.FileChooserNative({title: 'Enregistrer', transient_for: window,
      action: Gtk.FileChooserAction.SAVE, do_overwrite_confirmation: true});
    chooser.set_current_name(name);
    if (chooser.run() === Gtk.ResponseType.ACCEPT) download.set_destination(chooser.get_uri());
    else download.cancel();
    chooser.destroy();
    return true;
  });
});
view.connect('decide-policy', (_view, decision, kind) => {
  if (kind !== WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION) return false;
  const uri = decision.get_navigation_action().get_request().get_uri();
  decision.ignore();
  if (uri.startsWith('https://') || uri.startsWith('http://'))
    Gio.AppInfo.launch_default_for_uri(uri, null);
  return true;
});
window.add(view);
window.connect('destroy', () => Gtk.main_quit());
window.show_all();
view.load_uri(ARGV[0]);
Gtk.main();
