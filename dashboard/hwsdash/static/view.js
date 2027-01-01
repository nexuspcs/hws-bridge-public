/* Phone layout or computer layout? Decided here, before anything is drawn. Used by the page and by the sign-in page.

   A phone is recognised by its real screen, so it gets the phone layout even when its browser is set to ask for the
   computer version of every page (iPhone: "Request Desktop Website"). A browser set that way pretends to be 980 wide
   and shrinks the page to fit, so then everything is made bigger by the same amount. All sizes are in rem for that.
   A narrow window on a computer gets the phone layout too. */
"use strict";
(() => {
  const root = document.documentElement, meta = document.querySelector("meta[name=viewport]");
  const asWritten = meta.content;
  const narrow = matchMedia("(max-width: 760px)"), onItsSide = matchMedia("(orientation: landscape)");
  const [short, long] = [screen.width, screen.height].sort((a, b) => a - b);
  const onPhone = short > 0 && short <= 500 && navigator.maxTouchPoints > 0;
  let choice = null;                                  // "computer" once somebody asks for it at the foot of the page
  try { choice = localStorage.getItem("hws-view"); } catch (e) { /* private window: the default */ }

  function decide() {
    const phone = onPhone ? choice !== "computer" : narrow.matches;
    const real = onItsSide.matches ? long : short;
    const shrunk = root.clientWidth / real;
    const before = root.className + root.style.fontSize;
    root.classList.toggle("phone", phone);
    root.style.fontSize = phone && onPhone && shrunk > 1.2 ? `${(16 * shrunk).toFixed(2)}px` : "";
    if (root.className + root.style.fontSize !== before) dispatchEvent(new Event("hws-view"));
  }
  window.HWSView = {
    onPhone,
    phone: () => root.classList.contains("phone"),
    unit: () => (parseFloat(getComputedStyle(root).fontSize) || 16) / 16,
    choose(v) {
      choice = v;
      try { localStorage.setItem("hws-view", v); } catch (e) { /* private window: this visit only */ }
      fit();
    },
  };
  function fit() {
    // The computer layout on a phone needs a wide page to live in.
    if (onPhone) meta.content = choice === "computer" ? "width=980" : asWritten;
    decide();
  }
  fit();
  addEventListener("resize", decide);
  addEventListener("load", decide);
})();
