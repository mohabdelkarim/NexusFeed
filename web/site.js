// Everything on the site works without this file. It adds search and a warning about late checks.
const checked = document.querySelector("[data-checked]");
if (checked) {
  const hours = (Date.now() - Date.parse(checked.dateTime)) / 36e5;
  if (hours > 24) checked.append(` (${Math.floor(hours)} hours ago, later than usual)`);
}

const form = document.getElementById("search");
if (form) {
  const input = form.elements.q;
  const count = document.getElementById("count");
  const sections = [...document.querySelectorAll("main section")];
  const filter = () => {
    const words = input.value.toLowerCase().split(/\s+/).filter(Boolean);
    let found = 0;
    for (const section of sections) {
      let visible = 0;
      for (const story of section.querySelectorAll(".story")) {
        const text = `${story.querySelector("a").textContent} ${story.querySelector(".meta span").textContent}`;
        story.hidden = !words.every((word) => text.toLowerCase().includes(word));
        if (!story.hidden) visible++;
      }
      section.hidden = !visible;
      found += visible;
    }
    count.textContent = words.length ? `${found} ${found === 1 ? "story" : "stories"} found` : "";
    const url = new URL(location.href);
    if (words.length) url.searchParams.set("q", input.value.trim());
    else url.searchParams.delete("q");
    history.replaceState(null, "", url);
  };
  input.value = new URLSearchParams(location.search).get("q") || "";
  input.addEventListener("input", filter);
  form.addEventListener("submit", (event) => event.preventDefault());
  form.hidden = false;
  if (input.value) filter();
}
