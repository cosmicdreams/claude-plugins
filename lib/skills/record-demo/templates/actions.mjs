// One async function per clip beat in beats.json, keyed by beat id. Replace these examples.
// Stage first (login, open the page), then go(): the clip the viewer sees starts there.
// Helpers: page, go, wait, login, open, scrollTo, ring, point, type, click, choose, select, expectText.
// choose/select/expectText record what the site really did in clips/choices.json and fail the
// beat on a mismatch, so a wrong autocomplete pick never reaches the video.
export const BEATS = {
  c1: async ({ go, open, wait, point }) => {
    await open('/');
    go();
    await wait(800);
    await point('h1', 1500);
  },
  c2: async ({ go, open, wait, point, ring, scrollTo }) => {
    await open('/node/1');
    go();
    await scrollTo('main', 40);
    await ring('main');
    await point('main h1, main h2', 2500);
    await wait(800);
  },
};
