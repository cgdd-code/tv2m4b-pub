/* Verhalten der Projektseite: Hell/Dunkel (inkl. heller/dunkler Screenshots), Kopieren,
   Lightbox, Hinweis auf die andere Sprache.
   Jede Sprache hat eigene Seiten (gebaut mit scripts/build_site.py); hier wird nichts übersetzt
   und nie automatisch umgeleitet. Ohne JavaScript bleiben alle Inhalte lesbar. */

(function () {
  "use strict";

  var root = document.documentElement;
  var HINT_KEY = "tv2m4b-lang-hint";
  var THEME_KEY = "tv2m4b-theme";

  function storageGet(key) {
    try {
      return localStorage.getItem(key);
    } catch (error) {
      return null;
    }
  }

  function storageSet(key, value) {
    try {
      localStorage.setItem(key, value);
    } catch (error) {
      /* Privater Modus: die Wahl gilt dann nur für diesen Aufruf. */
    }
  }

  function systemTheme() {
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }

  function currentTheme() {
    var set = root.getAttribute("data-theme");
    if (set === "light" || set === "dark") {
      return set;
    }
    return systemTheme();
  }

  function syncChrome() {
    var theme = currentTheme();
    var themeButton = document.getElementById("theme-toggle");
    if (themeButton) {
      themeButton.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
    }
    /* Screenshots: helle bzw. dunkle Fassung passend zur Seite. */
    document.querySelectorAll("img[data-src-dark]").forEach(function (img) {
      var src = img.getAttribute(theme === "dark" ? "data-src-dark" : "data-src-light");
      if (src && img.getAttribute("src") !== src) {
        img.setAttribute("src", src);
      }
    });
    if (dialog && dialog.open) {
      fillLightbox();
    }
  }

  function applyTheme(theme, persist) {
    root.setAttribute("data-theme", theme);
    if (persist) {
      storageSet(THEME_KEY, theme);
    }
    syncChrome();
  }

  /* Bevorzugt der Browser die andere Sprache, einen Link dorthin anbieten (einmal ausblendbar). */
  var hint = document.getElementById("lang-hint");
  if (hint) {
    var prefers = (navigator.language || "").toLowerCase().indexOf("de") === 0 ? "de" : "en";
    hint.hidden = prefers === root.lang || storageGet(HINT_KEY) === "aus";
    hint.querySelector("button").addEventListener("click", function () {
      hint.hidden = true;
      storageSet(HINT_KEY, "aus");
    });
  }

  var themeButton = document.getElementById("theme-toggle");
  if (themeButton) {
    themeButton.addEventListener("click", function () {
      applyTheme(currentTheme() === "dark" ? "light" : "dark", true);
    });
  }

  var media = window.matchMedia("(prefers-color-scheme: dark)");
  if (media.addEventListener) {
    media.addEventListener("change", function () {
      if (!storageGet(THEME_KEY)) {
        syncChrome();
      }
    });
  }

  function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      var area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.left = "-9999px";
      document.body.appendChild(area);
      area.select();
      var ok = false;
      try {
        ok = document.execCommand("copy");
      } catch (error) {
        ok = false;
      }
      document.body.removeChild(area);
      if (ok) {
        resolve();
      } else {
        reject(new Error("copy"));
      }
    });
  }

  document.querySelectorAll("[data-copy]").forEach(function (button) {
    button.addEventListener("click", function () {
      var node = document.getElementById(button.getAttribute("data-copy"));
      if (!node) {
        return;
      }
      var text = node.innerText.replace(/\s+$/, "");
      copyText(text).then(function () {
        button.classList.add("is-copied");
        window.setTimeout(function () {
          button.classList.remove("is-copied");
        }, 1600);
      }).catch(function () {
        /* Auswahl bleibt im Block; ohne Zwischenablage gibt es nichts zu melden. */
      });
    });
  });

  var dialog = document.getElementById("lightbox");
  var lightImg = document.getElementById("lightbox-img");
  var lightCap = document.getElementById("lightbox-caption");
  var figures = Array.prototype.slice.call(document.querySelectorAll(".gallery figure, .shot"));
  var index = 0;

  function fillLightbox() {
    var figure = figures[index];
    if (!figure || !lightImg) {
      return;
    }
    var img = figure.querySelector("img");
    lightImg.src = img.currentSrc || img.src;
    lightImg.alt = img.alt;
    lightCap.textContent = figure.querySelector("figcaption").innerText;
  }

  function show(next) {
    if (!figures.length || !dialog.showModal) {
      return;
    }
    index = (next + figures.length) % figures.length;
    fillLightbox();
    if (!dialog.open) {
      dialog.showModal();
    }
  }

  figures.forEach(function (figure, i) {
    var button = figure.querySelector(".zoom");
    if (!button) {
      return;
    }
    button.addEventListener("click", function () {
      show(i);
    });
  });

  document.querySelectorAll("[data-step]").forEach(function (button) {
    button.addEventListener("click", function () {
      show(index + Number(button.getAttribute("data-step")));
    });
  });

  if (dialog) {
    /* Schließen-Knopf; Escape schließt das dialog-Element von selbst. */
    var closeButton = dialog.querySelector("[data-close]");
    if (closeButton) {
      closeButton.addEventListener("click", function () {
        dialog.close();
      });
    }
    dialog.addEventListener("click", function (event) {
      if (event.target === dialog) {
        dialog.close();
      }
    });
    dialog.addEventListener("keydown", function (event) {
      if (event.key === "ArrowLeft") {
        event.preventDefault();
        show(index - 1);
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        show(index + 1);
      }
    });
  }

  syncChrome();
})();
