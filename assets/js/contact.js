"use strict";

const form = document.getElementById("contact-form");
const feedback = document.getElementById("feedback");
const localContact = document.getElementById("local-contact");
const endpoint = "admin/index.php?contact=1";

function showFeedback(key) {
  feedback.dataset.i18n = key;
  feedback.textContent = translations[document.documentElement.lang][key];
}

function describeLocalContact() {
  const text = localContact.querySelector('span');
  const key = navigator.onLine ? 'contactInternet' : 'contactOffline';
  text.dataset.i18n = key;
  text.textContent = translations[document.documentElement.lang]?.[key] || translations.fr[key];
}

async function openContact() {
  if (location.protocol !== "https:") {
    describeLocalContact();
    window.addEventListener('online', describeLocalContact);
    window.addEventListener('offline', describeLocalContact);
    localContact.hidden = false;
    return;
  }
  const hosted = location.origin + location.pathname === localContact.querySelector("a").href;
  if (hosted) {
    form.hidden = false;
    return;
  }
  try {
    const response = await fetch(endpoint, {credentials: "omit", cache: "no-store"});
    if (!response.ok || (await response.json()).available !== true) throw new Error();
    form.hidden = false;
  } catch {
    describeLocalContact();
    localContact.hidden = false;
  }
}

form.addEventListener("submit", async event => {
  event.preventDefault();
  const button = form.querySelector("button");
  if (button.disabled) return;
  button.disabled = true;
  showFeedback("contactSending");
  try {
    const response = await fetch(endpoint, {
      method: "POST", credentials: "omit", headers: {"Content-Type": "application/json"},
      body: JSON.stringify(Object.fromEntries(new FormData(form)))
    });
    const result = await response.json();
    if (response.ok && result.accepted === true) {
      form.reset();
      form.hidden = true;
      showFeedback("contactAccepted");
    } else if (response.status === 429) {
      showFeedback("contactLimit");
    } else if (response.status === 422) {
      showFeedback("contactInvalid");
    } else {
      throw new Error();
    }
  } catch {
    showFeedback("contactFailed");
  } finally {
    button.disabled = false;
  }
});
openContact();
