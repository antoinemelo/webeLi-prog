const form = document.getElementById("source-form");
if (form) {
  const editor = form.elements.content;
  let dirty = editor.dataset.draft === "true";
  editor.addEventListener("input", () => { dirty = true; });
  form.addEventListener("submit", () => { dirty = false; });
  window.addEventListener("beforeunload", event => {
    if (dirty) {
      event.preventDefault();
      event.returnValue = "";
    }
  });
}
