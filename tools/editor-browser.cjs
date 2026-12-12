// Interact through the user-facing surface; read the complete document even when virtualized.
module.exports = function editor(page, selector='#code') {
  const field=page.locator(selector);
  const content=field.locator('xpath=following-sibling::div[contains(@class,"tec-editor")][1]').locator('.cm-content');
  return {
    fill: async text=>{await content.click();await content.press('ControlOrMeta+a');await page.keyboard.insertText(text);},
    focus:()=>content.focus(), press:key=>content.press(key), click:()=>content.click(),
    inputValue:()=>field.evaluate(el=>el.value), evaluate:(fn,arg)=>field.evaluate(fn,arg)
  };
};
