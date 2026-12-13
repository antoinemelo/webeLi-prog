// Run by macOS's osascript with one JSON argument, outside the WebKit event loop.
ObjC.import('AppKit');

function centerPanel(panel) {
  // JXA invokes the no-argument NSWindow.center selector through property access.
  panel.center;
  const screens = $.NSScreen.screens;
  if (!(screens?.count > 1)) return;

  // Some AppKit panels have no frame until presentation. Keep native centering then.
  const size = panel.frame?.size;
  const pointer = $.NSEvent.mouseLocation;
  if (!(size?.width > 0 && size.height > 0) || !pointer) return;
  for (let i = 0; i < screens.count; i++) {
    const screen = screens.objectAtIndex(i);
    const frame = screen.frame;
    if (!frame || !$.NSPointInRect(pointer, frame)) continue;
    const area = screen.visibleFrame;
    if (area?.origin && area.size?.width > 0 && area.size.height > 0) {
      panel.setFrameOrigin($.NSMakePoint(area.origin.x + Math.max(0, area.size.width - size.width) / 2,
                                         area.origin.y + Math.max(0, area.size.height - size.height) / 2));
    }
    break;
  }
}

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
  centerPanel(panel);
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
