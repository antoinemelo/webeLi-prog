Theme.init({canWrite: true});
document.querySelector(".preferences").hidden = false;
const language = document.getElementById("language");
if (language) {
  language.value = document.documentElement.lang;
  language.addEventListener("change", () => setLang(language.value));
}
