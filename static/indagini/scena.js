/* Disegna una scena: lo sfondo e gli oggetti incollati sopra, su un palco
   sempre 16:9 grande quanto entra nel contenitore. */
window.Palco = (function () {
    "use strict";
    const { crea, urlImmagine } = window.Indagini;
    const ALFA_MINIMA = 12;     // sotto questa opacità (su 255) il pixel non si tocca

    const pennello = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
    pennello.canvas.width = pennello.canvas.height = 1;

    class Palco {
        /* suRidimensiona(): il palco ha cambiato misura */
        constructor(contenitore, suRidimensiona) {
            this.contenitore = contenitore;
            this.sfondo = crea("img", { class: "palco__sfondo", alt: "", draggable: false, hidden: true });
            this.strato = crea("div", { class: "palco__strato" });
            this.el = crea("div", { class: "palco" }, this.sfondo, this.strato);
            this.oggetti = new Map();   // id -> { dati, img }
            contenitore.append(this.el);
            new ResizeObserver(() => {
                this._misura();
                if (suRidimensiona) suRidimensiona();
            }).observe(contenitore);
            this._misura();
        }

        _misura() {
            const stile = getComputedStyle(this.contenitore);
            const w = this.contenitore.clientWidth - parseFloat(stile.paddingLeft) - parseFloat(stile.paddingRight);
            const h = this.contenitore.clientHeight - parseFloat(stile.paddingTop) - parseFloat(stile.paddingBottom);
            this.larghezza = Math.max(0, Math.min(w, h * 16 / 9));
            this.altezza = this.larghezza * 9 / 16;
            this.el.style.width = this.larghezza + "px";
            this.el.style.height = this.altezza + "px";
        }

        /* classe(oggetto): classi in più per l'immagine. Gli elementi si
           riusano, così le GIF non ripartono e nulla sfarfalla. */
        disegna(scena, classe) {
            const sorgente = scena && scena.sfondo_id ? urlImmagine(scena.sfondo_id) : null;
            this.sfondo.hidden = !sorgente;
            if (sorgente && this.sfondo.getAttribute("src") !== sorgente) this.sfondo.src = sorgente;
            this.sfondo.style.objectFit = scena && scena.adattamento === "adatta" ? "contain" : "cover";

            const vecchi = this.oggetti;
            this.oggetti = new Map();
            (scena ? scena.oggetti : []).forEach((o, i) => {
                const url = urlImmagine(o.immagine_id);
                let img = vecchi.get(o.id) && vecchi.get(o.id).img;
                if (!img || img.getAttribute("src") !== url) {
                    img = crea("img", { src: url, alt: "", draggable: false });
                }
                img.className = "palco__oggetto " + ((classe && classe(o)) || "");
                this.oggetti.set(o.id, { dati: o, img });
                this.posiziona(img, o);
                img.style.opacity = o.opacita;
                if (this.strato.children[i] !== img) this.strato.insertBefore(img, this.strato.children[i] || null);
            });
            while (this.strato.children.length > this.oggetti.size) this.strato.lastChild.remove();
        }

        posiziona(el, o, senzaSpecchio) {
            el.style.left = o.x * 100 + "%";
            el.style.top = o.y * 100 + "%";
            el.style.width = o.larghezza * 100 + "%";
            el.style.height = o.altezza * 100 + "%";
            const specchio = senzaSpecchio ? "" : ` scale(${o.specchio_x ? -1 : 1}, ${o.specchio_y ? -1 : 1})`;
            el.style.transform = `translate(-50%, -50%) rotate(${o.rotazione}deg)${specchio}`;
        }

        /* Punto dello schermo in pixel del palco */
        punto(e) {
            const r = this.el.getBoundingClientRect();
            return { x: e.clientX - r.left, y: e.clientY - r.top };
        }

        /* Id degli oggetti sotto il puntatore, dal più alto. Le parti
           trasparenti di un'immagine non contano. */
        sotto(e) {
            const p = this.punto(e);
            if (p.x < 0 || p.y < 0 || p.x > this.larghezza || p.y > this.altezza) return [];
            return [...this.oggetti.values()].reverse()
                .filter(({ dati, img }) => this._tocca(p, dati, img)).map(({ dati }) => dati.id);
        }

        _tocca(p, o, img) {
            const a = -o.rotazione * Math.PI / 180;
            const dx = p.x - o.x * this.larghezza, dy = p.y - o.y * this.altezza;
            let u = (dx * Math.cos(a) - dy * Math.sin(a)) / (o.larghezza * this.larghezza) + 0.5;
            let v = (dx * Math.sin(a) + dy * Math.cos(a)) / (o.altezza * this.altezza) + 0.5;
            if (u < 0 || v < 0 || u >= 1 || v >= 1) return false;
            if (!img.complete || !img.naturalWidth) return true;
            if (o.specchio_x) u = 1 - u;
            if (o.specchio_y) v = 1 - v;
            pennello.clearRect(0, 0, 1, 1);
            pennello.drawImage(img, -Math.floor(u * img.naturalWidth), -Math.floor(v * img.naturalHeight));
            return pennello.getImageData(0, 0, 1, 1).data[3] >= ALFA_MINIMA;
        }
    }

    return Palco;
})();
