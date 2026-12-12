const preferences = document.querySelector(".preferences");
document.getElementById("language").addEventListener("change", event => setLang(event.target.value));
preferences.hidden = false;

const toolGrid = document.querySelector(".tool-grid");
if (toolGrid) {
  function sortTools() {
    const collator = new Intl.Collator(document.documentElement.lang);
    const cards = Array.from(toolGrid.children);
    cards.sort((a, b) => collator.compare(a.querySelector("h2").textContent, b.querySelector("h2").textContent));
    toolGrid.append(...cards);
  }
  document.addEventListener("tec-language-change", sortTools);
  sortTools();
}
Theme.init({canWrite: true});
