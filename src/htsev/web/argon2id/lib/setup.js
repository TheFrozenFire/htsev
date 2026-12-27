import argon2id from "./argon2id.js";

let isSIMDSupported;
async function wasmLoader(memory, getSIMD, getNonSIMD) {
  const importObject = { env: { memory } };
  if (isSIMDSupported === undefined) {
    try {
      const loaded = await getSIMD(importObject);
      isSIMDSupported = true;
      return loaded;
    } catch(e) {
      isSIMDSupported = false;
    }
  }

  const loader = isSIMDSupported ? getSIMD : getNonSIMD;
  const loaded = await loader(importObject);
  if (loaded !== null && loaded !== undefined && loaded.instance) {
    return loaded;
  }
  return { instance: loaded };
}

export default async function setupWasm(getSIMD, getNonSIMD) {
  const memory = new WebAssembly.Memory({
    // Pages of 64 KiB. The imported wasm memory has no minimum, so this can
    // start small and grow. 8192 KiB of Argon2 blocks plus the utility
    // buffers fit under 16 MiB, which a Worker isolate can hold.
    initial: 16,
    maximum: 256,
  });
  const wasmModule = await wasmLoader(memory, getSIMD, getNonSIMD);

  /**
   * Argon2id hash function
   * @callback computeHash
   * @param {Object} params
   * @param {Uint8Array} params.password - password
   * @param {Uint8Array} params.salt - salt
   * @param {Integer} params.parallelism
   * @param {Integer} params.passes
   * @param {Integer} params.memorySize - in kibibytes
   * @param {Integer} params.tagLength - output tag length
   * @param {Uint8Array} [params.ad] - associated data (optional)
   * @param {Uint8Array} [params.secret] - secret data (optional)
   * @return {Uint8Array} argon2id hash
   */
  const computeHash = (params) => argon2id(params, { instance: wasmModule.instance, memory });

  return computeHash;
}
