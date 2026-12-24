// The quoting cost calculator and the sample drawing check. Runs in the browser; sends nothing anywhere.
(function () {
  "use strict";
  document.documentElement.classList.add("js");
  var WEEKS = 50, own = location.hash.length > 1; // the email only quotes numbers the visitor set, never our examples
  var form = document.querySelector(".calc");
  var fields = Array.prototype.slice.call(form.querySelectorAll("input"));
  var out = function (id) { return document.getElementById(id); };
  var whole = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
  var money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });

  function value(name) {
    var el = form.elements[name], n = parseFloat(el.value);
    if (!isFinite(n)) return 0;
    return Math.min(Math.max(n, 0), parseFloat(el.max));
  }

  // Numbers can travel in the link (#quotes=12&hours=1.5) so an owner can send theirs to a partner.
  function fromLink() {
    var q = new URLSearchParams(location.hash.slice(1));
    fields.forEach(function (el) {
      var n = parseFloat(q.get(el.name));
      if (isFinite(n) && n >= 0 && n <= parseFloat(el.max)) el.value = n;
    });
  }

  function show() {
    var hours = value("quotes") * value("hours") * WEEKS;
    var cost = hours * value("rate");
    var missed = value("skipped") * 12 * (value("win") / 100) * value("job");
    out("cost").textContent = money.format(cost);
    out("hours-out").textContent = whole.format(hours) + " hours a year, or " + whole.format(hours / 40) + " full work weeks";
    out("missed").textContent = money.format(missed);
    var ask = out("ask");
    ask.href = "mailto:founder@calsteadstudios.com?subject=" + encodeURIComponent("A Quote Prepper for our shop") +
      "&body=" + encodeURIComponent("Hi Calstead,\n\n" + (own ? "We spend about " + whole.format(hours) + " hours a year on quotes (" + money.format(cost) +
      ").\n\n" : "") + "Shop name:\n\nWhat we make:\n");
  }

  function copy(text, button, done) {
    var label = button.textContent;
    function say(words) { button.textContent = words; setTimeout(function () { button.textContent = label; }, 2200); }
    if (!navigator.clipboard) { say("Copying is blocked here"); return; }
    navigator.clipboard.writeText(text).then(function () { say(done); }, function () { say("Copying is blocked here"); });
  }

  fromLink();
  show();
  form.addEventListener("input", function () { own = true; show(); });
  form.addEventListener("submit", function (e) { e.preventDefault(); });
  out("share").addEventListener("click", function () {
    var q = new URLSearchParams();
    fields.forEach(function (el) { q.set(el.name, value(el.name)); });
    copy(location.href.split("#")[0] + "#" + q, this, "Link copied");
  });

  var sample = document.querySelector(".check"), look = out("look");
  sample.classList.add("unread");
  look.hidden = false;
  look.addEventListener("click", function () {
    sample.classList.remove("unread");
    sample.classList.add("read");
    out("letter").hidden = false;
    out("told").textContent = "Four things to ask about before quoting.";
    look.hidden = true;
    out("told").focus();
  });
  out("letter").hidden = true;
  out("copy").addEventListener("click", function () { copy(out("words").innerText, this, "Email copied"); });
})();
