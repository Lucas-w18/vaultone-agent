// Opened from another app or site, the browser holds the login cookie back (SameSite=Strict) and this page appears
// although you are logged in. A request from the page itself carries the cookie: if it is good, go on.
"use strict";
(async () => {
  try {
    if (Date.now() - Number(sessionStorage.getItem("login-went") || 0) < 5000) return;      // it did not help: no loop
    const r = await fetch("/api/rules", { credentials: "same-origin" });
    if (r.ok) { sessionStorage.setItem("login-went", String(Date.now())); location.replace("/" + location.search); }
  } catch (e) { /* no connection: the form is there */ }
})();
