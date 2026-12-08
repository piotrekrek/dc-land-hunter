// Apply the saved theme before first paint to avoid a flash. Loaded by index.html as a classic (blocking) script.
try {
  const t = localStorage.getItem("dclh-theme");
  const dark = t === "dark" || (t !== "light" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.classList.toggle("dark", dark);
} catch {}
