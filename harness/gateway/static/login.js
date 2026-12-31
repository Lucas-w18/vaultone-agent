"use strict";
(async () => {
  function pair() {
    if (!location.hash.startsWith("#pair=")) return false;
    const code = location.hash.slice(6);
    history.replaceState(null, "", "/");
    // Use the ordinary form redirect so cookies, bad logins and throttling work alike.
    const form = document.createElement("form");
    form.method = "post";
    form.action = "/login";
    const input = document.createElement("input");
    input.type = "hidden";
    input.name = "pair";
    input.value = code;
    form.appendChild(input);
    document.documentElement.appendChild(form);
    form.submit();
    return true;
  }
  // Pasting a link over the open page changes only the hash and doesn't reload the script.
  window.addEventListener("hashchange", pair);
  if (pair() || document.querySelector('meta[name="csrf"]')) return;
  // A link from another app may leave out the Strict cookie. A same-site request carries it.
  try {
    if (Date.now() - Number(sessionStorage.getItem("login-went") || 0) < 5000) return;      // it did not help: no loop
    const r = await fetch("/api/rules", { credentials: "same-origin" });
    if (r.ok) { sessionStorage.setItem("login-went", String(Date.now())); location.replace("/" + location.search); }
  } catch (e) { /* no connection: the form is there */ }
})();
