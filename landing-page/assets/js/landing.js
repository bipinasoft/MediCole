/* MediCole landing page behaviour */
(function () {
  "use strict";

  var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* ---------- Hero: the bill prints line by line, once ---------- */
  var receipt = document.getElementById("receipt");
  if (receipt && !reduceMotion) {
    document.documentElement.classList.add("js-anim");
    var items = Array.prototype.slice.call(receipt.querySelectorAll(".ritem"));
    var totals = document.getElementById("receiptTotals");
    var toast = document.getElementById("toast");
    var code = document.getElementById("scanCode");
    var bar = document.querySelector(".scanbar");
    var codes = ["8901234567012", "8904091100342", "8901725181130", "8906002391585"];

    var t = 500;
    items.forEach(function (el, i) {
      setTimeout(function () {
        if (code) code.textContent = codes[i] || code.textContent;
        if (bar) { bar.classList.add("is-beep"); setTimeout(function () { bar.classList.remove("is-beep"); }, 220); }
        el.classList.add("is-in");
        if (i === 2 && toast) toast.classList.add("is-in");
      }, t);
      t += 650;
    });
    setTimeout(function () { if (totals) totals.classList.add("is-in"); }, t);
  }

  /* ---------- Expiry rack filter ---------- */
  var rack = document.querySelector(".rack");
  if (rack) {
    var chips = rack.querySelectorAll(".chip");
    var packs = rack.querySelectorAll(".pack");
    var count = document.getElementById("rackCount");
    var names = { expired: "expired", sellfirst: "sell first", soon: "expiring soon" };

    Array.prototype.forEach.call(chips, function (chip) {
      chip.addEventListener("click", function () {
        var f = chip.getAttribute("data-filter");
        Array.prototype.forEach.call(chips, function (c) {
          var on = c === chip;
          c.classList.toggle("is-on", on);
          c.setAttribute("aria-pressed", on ? "true" : "false");
        });
        var n = 0;
        Array.prototype.forEach.call(packs, function (p) {
          var match = f === "all" || p.getAttribute("data-status") === f;
          p.classList.toggle("is-match", match && f !== "all");
          if (match) n++;
        });
        rack.classList.toggle("is-filtered", f !== "all");
        if (count) {
          count.textContent = f === "all"
            ? "12 batches on 3 racks"
            : n + (n === 1 ? " batch is " : " batches are ") + names[f];
        }
      });
    });
  }

  /* ---------- Demo form: opens an email to the sales team ---------- */
  var form = document.getElementById("demoForm");
  if (form) {
    var status = document.getElementById("demoStatus");
    var mobileField = document.getElementById("mobileField");
    var mobile = document.getElementById("f-mobile");
    var help = document.getElementById("f-mobile-help");

    mobile.addEventListener("input", function () {
      mobile.value = mobile.value.replace(/\D/g, "").slice(0, 10);
    });

    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var name = form.name.value.trim();
      var shop = form.shop.value.trim();
      var city = form.city.value.trim();
      var mob = mobile.value.trim();
      status.classList.remove("is-error");
      mobileField.classList.remove("mc-field--error");
      help.textContent = "10-digit mobile number";

      if (!name || !shop) {
        status.textContent = "Enter your name and your medical store name.";
        status.classList.add("is-error");
        (name ? form.shop : form.name).focus();
        return;
      }
      if (!/^[6-9]\d{9}$/.test(mob)) {
        mobileField.classList.add("mc-field--error");
        help.textContent = "Enter a 10-digit mobile number starting with 6, 7, 8 or 9.";
        status.textContent = "";
        mobile.focus();
        return;
      }
      var to = form.getAttribute("data-email");
      var subject = "MediCole demo request: " + shop;
      var body = "Name: " + name + "\nMedical store: " + shop + "\nCity: " + city + "\nMobile: " + mob;
      window.location.href = "mailto:" + to + "?subject=" + encodeURIComponent(subject) + "&body=" + encodeURIComponent(body);
      status.textContent = "Your email app is opening with the details filled in. Send it and we will call you to fix a time.";
    });
  }
})();
