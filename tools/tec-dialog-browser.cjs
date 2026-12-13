// Drive the same in-page controls as a pupil, including while a workshop awaits a choice.
module.exports = async function tecDialogs(page, answer) {
  page.on('dialog', async dialog => {
    if (dialog.type() === 'beforeunload') return dialog.accept();
    await dialog.dismiss();
    throw new Error('Unexpected browser dialog: ' + dialog.message());
  });
  await page.exposeBinding('answerTecDialog', async ({frame}, kind, message, initial) => {
    const box = frame.locator('dialog.tec-dialog[open]');
    return answer({
      type: () => kind, message: () => message, defaultValue: () => initial,
      async accept(value) {
        if (kind === 'prompt' && value !== undefined) await box.locator('input').fill(value);
        await box.locator('[type=submit]').evaluate(button => button.click());
      },
      async dismiss() {
        if (kind === 'alert') await box.locator('[type=submit]').evaluate(button => button.click());
        else await box.locator('[type=button]').evaluate(button => button.click());
      }
    });
  });
  await page.addInitScript(() => {
    if (window !== window.top) return;
    const seen = new WeakSet();
    new MutationObserver(() => {
      const box = document.querySelector('dialog.tec-dialog[open]');
      if (!box || seen.has(box)) return;
      seen.add(box);
      window.answerTecDialog(box.dataset.kind, box.querySelector('p').textContent, box.querySelector('input').value);
    }).observe(document, {subtree:true, childList:true, attributes:true, attributeFilter:['open']});
  });
};

// Inline dialogs allow the page to keep running while the user considers a choice.
module.exports.settled = page => page.locator('dialog.tec-dialog').waitFor({state:'detached'});
