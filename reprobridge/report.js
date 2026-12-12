"use strict";
const all = selector => Array.from(document.querySelectorAll(selector));
function switcher(controls, panes) {
  const buttons = all(controls), sections = all(panes);
  function select(index) {
    sections.forEach((pane, i) => {
      pane.hidden = i !== index;
      buttons[i].setAttribute("aria-pressed", String(i === index));
    });
    const hit = sections[index]?.querySelector(".hit");
    if (hit) hit.parentElement.scrollTop = hit.offsetTop - hit.parentElement.offsetTop - 90;
  }
  buttons.forEach((button, i) => button.addEventListener("click", () => select(i)));
  select(0);
}
switcher("[data-tab]", ".page");
switcher("[data-file]", ".file");
document.querySelector("input").addEventListener("input", event => {
  const query = event.target.value.toLowerCase();
  all("[data-file]").forEach(b => b.hidden = !b.firstChild.textContent.toLowerCase().includes(query));
});
const copy = document.querySelector("#copy");
copy.addEventListener("click", async () => {
  const draft = document.querySelector("#draft");
  try {
    await navigator.clipboard.writeText(draft.textContent);
    copy.textContent = "Copied";
  } catch {
    window.getSelection().selectAllChildren(draft);
    copy.textContent = "Selected · copy manually";
  }
});
