export const INTRO_KEY = "ohs.intro.seen";

/** Runs before first paint: decides whether the intro plays, so nothing flashes either way. */
export const INTRO_BOOT = `(function(){try{var d=document.documentElement;var q=location.search.indexOf("intro=1")>-1;
var seen=sessionStorage.getItem("${INTRO_KEY}");var rm=window.matchMedia&&matchMedia("(prefers-reduced-motion: reduce)").matches;
d.dataset.intro=(q||(!seen&&!rm&&!navigator.webdriver))?"play":"done";}catch(e){document.documentElement.dataset.intro="done";}})();`;
