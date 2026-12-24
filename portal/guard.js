// Runs before anything else on every portal page.
// Sign-ins only ever travel over a secure connection.
if (location.protocol === "http:" && !/^(localhost|127\.0\.0\.1)$/.test(location.hostname)) location.replace("https:" + location.href.slice(5));
// Never shown inside another site, so nobody can be tricked into pressing a button here.
if (top !== self) document.documentElement.style.display = "none";
