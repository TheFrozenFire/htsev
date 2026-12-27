import setupWasm from "./lib/setup.js";
import wasm from "./dist/no-simd.wasm";

let computeHash = null;

export async function ready() {
  if (computeHash !== null) {
    return;
  }
  computeHash = await setupWasm(
    () => {
      throw new Error("simd argon2 is disabled");
    },
    (importObject) => WebAssembly.instantiate(wasm, importObject),
  );
}

function asBytes(value) {
  if (value instanceof Uint8Array) {
    return value;
  }
  const length = value.byteLength ?? value.length;
  const out = new Uint8Array(length);
  for (let index = 0; index < length; index += 1) {
    out[index] = value[index];
  }
  return out;
}

export function hashRaw(password, salt, passes, memorySize, parallelism, tagLength) {
  if (computeHash === null) {
    throw new Error("argon2 wasm is not ready");
  }
  return computeHash({
    password: asBytes(password),
    salt: asBytes(salt),
    parallelism,
    passes,
    memorySize,
    tagLength,
  });
}
