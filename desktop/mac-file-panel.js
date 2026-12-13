// Run by macOS's osascript with one JSON argument, outside the WebKit event loop.
ObjC.import('AppKit');

function makePanel(options, directoryURL) {
  const app = $.NSApplication.sharedApplication;
  app.setActivationPolicy($.NSApplicationActivationPolicyAccessory);
  const panel = options.save ? $.NSSavePanel.savePanel : $.NSOpenPanel.openPanel;
  if (options.save) {
    panel.title = options.download ? 'Télécharger' : 'Enregistrer sous';
    panel.nameFieldStringValue = options.name;
    if (directoryURL) panel.directoryURL = directoryURL;
  } else {
    panel.title = 'Ouvrir';
    panel.canChooseDirectories = false;
    panel.allowsMultipleSelection = options.multiple;
  }
  if (options.extensions.length) {
    panel.allowedFileTypes = options.extensions.map(ext => ext.slice(1));
    panel.allowsOtherFileTypes = true;
  }
  // Cocoa coordinates may be negative on a second display. Exclude the Dock and menu bar.
  const screens = $.NSScreen.screens;
  const pointer = $.NSEvent.mouseLocation;
  let screen = $.NSScreen.mainScreen;
  for (let i = 0; i < screens.count; i++) {
    const candidate = screens.objectAtIndex(i);
    if ($.NSPointInRect(pointer, candidate.frame)) { screen = candidate; break; }
  }
  const area = screen.visibleFrame, size = panel.frame.size;
  panel.setFrameOrigin($.NSMakePoint(area.origin.x + Math.max(0, area.size.width - size.width) / 2,
                                     area.origin.y + Math.max(0, area.size.height - size.height) / 2));
  return panel;
}

function run(argv) {
  const options = JSON.parse(argv[0]);
  let directoryURL;
  if (options.download) {
    const urls = $.NSFileManager.defaultManager.URLsForDirectoryInDomains($.NSDownloadsDirectory, $.NSUserDomainMask);
    if (Number(urls.count) > 0) directoryURL = urls.firstObject;
  }
  const panel = makePanel(options, directoryURL);
  $.NSApplication.sharedApplication.activateIgnoringOtherApps(true);
  if (Number(panel.runModal) !== Number($.NSModalResponseOK)) return '[]';
  if (options.save) return JSON.stringify([ObjC.unwrap(panel.URL.path)]);
  const urls = panel.URLs;
  const paths = [];
  for (let i = 0; i < urls.count; i++) paths.push(ObjC.unwrap(urls.objectAtIndex(i).path));
  return JSON.stringify(paths);
}
