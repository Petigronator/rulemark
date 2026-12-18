"use strict";
/* Notices that the user came back to this window after leaving it.

   Measured in the focus test of 2026-12-18, in Chrome and in the desktop window: after a dialog
   closes, the page also reports "left" and "came back", but 0 to 9 ms apart. The quickest real
   absence took 356 ms. In a browser the address bar cannot be told apart from leaving. */

const SHORTEST_ABSENCE_MS = 100;

function watchReturns(onReturn) {
  let leftAt = null; // stays null at launch: the window appearing is not a return
  window.addEventListener("blur", (event) => { leftAt = event.timeStamp; });
  window.addEventListener("focus", (event) => {
    const wasAway = leftAt !== null && event.timeStamp - leftAt >= SHORTEST_ABSENCE_MS;
    leftAt = null;
    if (wasAway) onReturn();
  });
}
