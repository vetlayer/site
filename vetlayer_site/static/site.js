/* The site's one script. It does two things, and every page works without it:
   1. a lint form that is on its way turns its button off and says what is happening;
   2. each command block gets a Copy button.
   It makes no network call, keeps nothing, and writes text with textContent only. */
"use strict";

(function () {
  var RUNNING = "Reading the tool list";
  var BUSY = "Asking the server for its tool list. A run stops after 8 seconds if there is no answer.";

  var GIVE_UP_MS = 15000; /* longer than a run's 10 second deadline */

  function watchForm(form) {
    var button = form.querySelector(".ask-row button[type=submit]");
    var row = form.querySelector(".ask-row");
    var input = form.querySelector(".ask-row input");
    if (!button || !row) {
      return;
    }
    var label = button.textContent;
    var err = form.querySelector(".err");
    var errParent = err ? err.parentNode : null;
    var errNext = err ? err.nextSibling : null;
    var invalid = input ? input.getAttribute("aria-invalid") : null;
    var describedby = input ? input.getAttribute("aria-describedby") : null;
    var busy = null;
    var sending = false;
    var giveUp = null;

    function reset() {
      clearTimeout(giveUp);
      giveUp = null;
      sending = false;
      button.disabled = false;
      button.textContent = label;
      if (busy && busy.parentNode) {
        busy.parentNode.removeChild(busy);
      }
      busy = null;
      if (err && !err.parentNode && errParent) {
        errParent.insertBefore(err, errNext && errNext.parentNode === errParent ? errNext : null);
      }
      if (input) {
        restore(input, "aria-invalid", invalid);
        restore(input, "aria-describedby", describedby);
      }
    }

    form.addEventListener("submit", function (event) {
      if (sending) {
        event.preventDefault();
        return;
      }
      sending = true;
      button.disabled = true;
      button.textContent = RUNNING;
      if (err && err.parentNode) {
        err.parentNode.removeChild(err);
      }
      if (input) {
        input.removeAttribute("aria-invalid");
        input.removeAttribute("aria-describedby");
      }
      busy = document.createElement("p");
      busy.className = "busy";
      busy.setAttribute("role", "status");
      busy.textContent = BUSY;
      row.parentNode.insertBefore(busy, row.nextSibling);
      /* Stop cancels the navigation and fires no pageshow, so give the form back */
      giveUp = setTimeout(function () {
        reset();
      }, GIVE_UP_MS);
    });

    /* the back button, the page cache and Firefox's restored form state */
    window.addEventListener("pageshow", reset);
  }

  function restore(element, name, value) {
    if (value === null) {
      element.removeAttribute(name);
    } else {
      element.setAttribute(name, value);
    }
  }

  function shownCommand(code) {
    return (code.innerText || code.textContent).replace(/\s+/g, " ").trim();
  }

  function addCopy(block) {
    var pre = block.querySelector("pre");
    var code = block.querySelector("code");
    if (!pre || !code || block.querySelector(".copy")) {
      return;
    }
    var button = document.createElement("button");
    var timer = null;
    button.className = "copy";
    button.type = "button";
    button.setAttribute("aria-live", "polite");
    button.textContent = "Copy";

    function say(text) {
      button.textContent = text;
      if (timer !== null) {
        clearTimeout(timer);
      }
      timer = setTimeout(function () {
        button.textContent = "Copy";
        timer = null;
      }, 2000);
    }

    function select() {
      var selection = window.getSelection();
      if (selection) {
        selection.selectAllChildren(code);
      }
    }

    button.addEventListener("click", function () {
      var done;
      try {
        done = navigator.clipboard.writeText(shownCommand(code));
      } catch (problem) {
        select();
        return;
      }
      Promise.resolve(done).then(
        function () {
          say("Copied");
        },
        function () {
          select();
        }
      );
    });
    pre.parentNode.insertBefore(button, pre.nextSibling);
  }

  var forms = document.querySelectorAll("form.ask");
  for (var i = 0; i < forms.length; i++) {
    watchForm(forms[i]);
  }
  if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    var blocks = document.querySelectorAll(".cmd");
    for (var j = 0; j < blocks.length; j++) {
      addCopy(blocks[j]);
    }
  }
})();
