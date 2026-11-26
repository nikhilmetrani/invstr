import { gain } from "../../format";

export const signed = (v: string | null) => (v == null ? "n/a" : gain(v));
export const tone = (v: string | null) => (v == null || Number(v) === 0 ? "" : Number(v) > 0 ? "up" : "dn");
