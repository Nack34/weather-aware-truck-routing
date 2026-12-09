import L from "leaflet";
import { rampColor } from "../lib/risk";
import type { HeatField, HeatmapResponse } from "../types";

/**
 * An ImageOverlay whose "image" is a canvas with one pixel per grid cell.
 *
 * The backend grid is regular in Web-Mercator, so stretching the canvas over the
 * grid bounds is geometrically exact, and the browser's bilinear scaling turns
 * the coarse cells into a smooth field for free. Repainting for a new slider
 * position only rewrites a few hundred pixels, so scrubbing and playback stay at
 * 60 fps; pan/zoom are handled by Leaflet's own ImageOverlay transforms.
 */
const CanvasOverlay = (L.ImageOverlay as unknown as { extend: (props: object) => new (...a: unknown[]) => L.ImageOverlay }).extend({
  _initImage(this: L.ImageOverlay & Record<string, any>) {
    const canvas = this._url as HTMLCanvasElement;
    this._image = canvas;
    L.DomUtil.addClass(canvas, "leaflet-image-layer");
    L.DomUtil.addClass(canvas, "heat-canvas");
    if (this._zoomAnimated) L.DomUtil.addClass(canvas, "leaflet-zoom-animated");
    (canvas as any).onselectstart = L.Util.falseFn;
    (canvas as any).onmousemove = L.Util.falseFn;
    if (this.options.zIndex) this._updateZIndex();
  },
});

export class HeatLayer {
  readonly overlay: L.ImageOverlay;
  private readonly canvas: HTMLCanvasElement;
  private readonly ctx: CanvasRenderingContext2D;
  private readonly image: ImageData;

  constructor(private readonly data: HeatmapResponse) {
    this.canvas = document.createElement("canvas");
    this.canvas.width = data.nx;
    this.canvas.height = data.ny;
    this.ctx = this.canvas.getContext("2d")!;
    this.image = this.ctx.createImageData(data.nx, data.ny);
    const bounds = L.latLngBounds(data.bounds[0], data.bounds[1]);
    this.overlay = new CanvasOverlay(this.canvas, bounds, { opacity: 1, interactive: false, zIndex: 250 });
  }

  /** Paint `field` at fractional hour `hour` (linear blend of the two nearest hours). */
  paint(field: HeatField, hour: number) {
    const { cells, fields, hours } = this.data;
    const values = fields[field];
    const n = cells.length;
    const h = Math.max(0, Math.min(hours, hour));
    const h0 = Math.floor(h);
    const h1 = Math.min(hours, h0 + 1);
    const t = h - h0;
    const px = this.image.data;
    px.fill(0);
    for (let k = 0; k < n; k++) {
      const a = values[h0 * n + k];
      const b = values[h1 * n + k];
      if (a == null && b == null) continue;
      const v = a == null ? b! : b == null ? a : a + (b - a) * t;
      const [r, g, bl, alpha] = rampColor(field, v);
      const o = cells[k] * 4;
      px[o] = r;
      px[o + 1] = g;
      px[o + 2] = bl;
      px[o + 3] = alpha * 255;
    }
    this.ctx.putImageData(this.image, 0, 0);
  }

  /** Value of `field` at a lat/lon (nearest cell), for the hover readout. */
  valueAt(field: HeatField, hour: number, lat: number, lon: number): number | null {
    const [[s, w], [nN, e]] = this.data.bounds;
    if (lat < s || lat > nN || lon < w || lon > e) return null;
    const merc = (la: number) => Math.log(Math.tan(Math.PI / 4 + (la * Math.PI) / 360));
    const i = Math.floor(((lon - w) / (e - w)) * this.data.nx);
    const j = Math.floor(((merc(nN) - merc(lat)) / (merc(nN) - merc(s))) * this.data.ny);
    const cell = j * this.data.nx + i;
    const k = this.data.cells.indexOf(cell);
    if (k < 0) return null;
    const v = this.data.fields[field][Math.round(hour) * this.data.cells.length + k];
    return v ?? null;
  }
}
