// Dashboard card: saves the current frame of the live view as a JPEG.
// Home Assistant never has the picture (the browser talks to the robot), so it
// is taken from the video on the page. It never opens the video itself.
(() => {
  const TYPE = "ecovacs-photo-card";
  const TEXTS = {
    en: {
      name: "Ecovacs photo",
      description: "Saves a photo of the live video of the robot",
      button: "Take photo",
      no_video: "No video is playing. Put the live camera on this page first.",
      saved: "Photo sent to the downloads",
      failed: "The photo could not be taken",
    },
    it: {
      name: "Foto Ecovacs",
      description: "Salva una foto del video dal vivo del robot",
      button: "Scatta foto",
      no_video:
        "Nessun video in riproduzione. Aggiungi prima la telecamera dal vivo a questa pagina.",
      saved: "Foto inviata ai download",
      failed: "Non è stato possibile scattare la foto",
    },
  };
  const texts = (language) =>
    TEXTS[(language || "").startsWith("it") ? "it" : "en"];

  // The video of the camera in the player of Home Assistant, in any shadow root.
  // Other cameras on the page are not taken. The last one wins (more-info).
  const findVideo = (root, entityId) => {
    let found = null;
    for (const element of root.querySelectorAll("*")) {
      if (
        element.localName === "ha-web-rtc-player" &&
        element.entityid === entityId
      ) {
        const video = element.shadowRoot?.querySelector("video");
        if (video?.srcObject && video.readyState >= 2 && video.videoWidth) {
          found = video;
        }
      }
      if (element.shadowRoot) {
        found = findVideo(element.shadowRoot, entityId) || found;
      }
    }
    return found;
  };

  const save = (blob, name) => {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = name;
    // No target: the iOS app would open a new window instead of downloading
    document.body.appendChild(link);
    link.click();
    link.remove();
    // The Android app reads the blob only after the click
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
  };

  class EcovacsPhotoCard extends HTMLElement {
    static getConfigForm() {
      return {
        schema: [
          {
            name: "entity",
            required: true,
            selector: {
              entity: { domain: "camera", integration: "ecovacs" },
            },
          },
        ],
      };
    }

    static getStubConfig(hass) {
      const camera = Object.values(hass.entities).find(
        (entry) =>
          entry.platform === "ecovacs" && entry.entity_id.startsWith("camera.")
      );
      return { entity: camera?.entity_id || "" };
    }

    setConfig(config) {
      if (!config.entity?.startsWith("camera.")) {
        throw new Error("Set entity to the camera of the robot");
      }
      this._config = config;
    }

    set hass(hass) {
      this._language = hass.locale?.language || hass.language;
      this._render();
    }

    getCardSize() {
      return 2;
    }

    _render() {
      if (!this._button) {
        const root = this.attachShadow({ mode: "open" });
        const card = document.createElement("ha-card");
        const style = document.createElement("style");
        style.textContent = `
          ha-card { padding: 16px; text-align: center; }
          button {
            font: inherit; cursor: pointer; padding: 10px 24px; border: 0;
            border-radius: 999px; color: var(--text-primary-color);
            background: var(--primary-color);
          }
          p { margin: 8px 0 0; }
          p:empty { margin: 0; }
        `;
        this._button = document.createElement("button");
        this._button.type = "button";
        this._button.addEventListener("click", () => this._take());
        // Read out by screen readers when it changes
        this._status = document.createElement("p");
        this._status.setAttribute("role", "status");
        card.append(this._button, this._status);
        root.append(style, card);
      }
      this._button.textContent = texts(this._language).button;
    }

    _say(key) {
      this._status.textContent = texts(this._language)[key];
    }

    _take() {
      const entity = this._config.entity;
      const video = findVideo(document, entity);
      if (!video) {
        this._say("no_video");
        return;
      }
      const canvas = document.createElement("canvas");
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      canvas.getContext("2d").drawImage(video, 0, 0);
      canvas.toBlob(
        (blob) => {
          if (!blob) {
            this._say("failed");
            return;
          }
          const time = new Date().toISOString().slice(0, 19).replace(/:/g, "-");
          save(blob, `${entity.slice("camera.".length)}-${time}.jpg`);
          this._say("saved");
        },
        "image/jpeg",
        0.92
      );
    }
  }

  if (!customElements.get(TYPE)) {
    customElements.define(TYPE, EcovacsPhotoCard);
    const { name, description } = texts(navigator.language);
    window.customCards = window.customCards || [];
    window.customCards.push({ type: TYPE, name, description });
  }
})();
