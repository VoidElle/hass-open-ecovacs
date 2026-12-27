// Run by test_photo_card.py: the card with just enough of a fake browser.
const assert = require("node:assert");

const node = (localName, extra = {}) => ({
  localName,
  children: [],
  attributes: {},
  append(...nodes) {
    this.children.push(...nodes);
  },
  querySelectorAll() {
    return this.children.flatMap((c) => [c, ...c.querySelectorAll()]);
  },
  querySelector(name) {
    return this.querySelectorAll().find((c) => c.localName === name) || null;
  },
  setAttribute(key, value) {
    this.attributes[key] = value;
  },
  addEventListener() {},
  remove() {},
  ...extra,
});
const withShadow = (element, ...children) => {
  element.shadowRoot = node("#shadow");
  element.shadowRoot.append(...children);
  return element;
};

const saved = [];
const drawn = [];
let blob = "blob";
const body = node("body", { appendChild: (link) => saved.push(link) });
const page = node("#document", {
  body,
  createElement: (name) =>
    node(name, {
      click() {},
      getContext: () => ({ drawImage: (video) => drawn.push(video) }),
      toBlob: (done) => done(blob),
    }),
});
let Card;
Object.assign(globalThis, {
  document: page,
  window: {},
  HTMLElement: class {
    attachShadow() {
      return (this.shadowRoot = node("#shadow"));
    }
  },
  customElements: { get: () => Card, define: (_, card) => (Card = card) },
  setTimeout: () => {},
});
URL.createObjectURL = () => "blob:photo";

require("../custom_components/ecovacs/photo_card.js");
assert.strictEqual(window.customCards[0].type, "ecovacs-photo-card");

const card = new Card();
assert.throws(() => card.setConfig({ entity: "switch.x" }));
card.setConfig({ entity: "camera.robot" });
card.hass = { locale: { language: "it" } };
const [, haCard] = card.shadowRoot.children;
const [button, status] = haCard.children;
assert.strictEqual(button.textContent, "Scatta foto");
assert.strictEqual(status.attributes.role, "status");

const player = (entityid, readyState) => {
  const video = node("video", { srcObject: {}, readyState, videoWidth: 640 });
  return [withShadow(node("ha-web-rtc-player", { entityid }), video), video];
};

// No player, another camera, a player without picture
const [other] = player("camera.door", 4);
const [stopped] = player("camera.robot", 0);
page.append(withShadow(node("hui-card"), other, stopped));
card._take();
assert.match(status.textContent, /Nessun video/);
assert.strictEqual(saved.length, 0);

// Two shadow roots deep
const [playing, video] = player("camera.robot", 4);
page.append(withShadow(node("hui-view"), withShadow(node("hui-image"), playing)));
card._take();
assert.deepStrictEqual(drawn, [video]);
assert.match(saved[0].download, /^robot-\d{4}-\d\d-\d\dT\d\d-\d\d-\d\d\.jpg$/);
assert.strictEqual(saved[0].href, "blob:photo");
assert.strictEqual(saved[0].target, undefined);

card.hass = { language: "de" };
assert.strictEqual(button.textContent, "Take photo");
blob = null;
card._take();
assert.strictEqual(status.textContent, "The photo could not be taken");
