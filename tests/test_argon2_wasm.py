"""The vendored Argon2id build matches argon2-cffi for the PoW parameters."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from argon2.low_level import Type, hash_secret_raw

ROOT = Path(__file__).resolve().parents[1]
SALT = b"htsev-argon2-pow"
TIME_COST = 1
MEMORY_KIB = 8192
PARALLELISM = 1
HASH_LEN = 32


def test_vendored_argon2id_matches_argon2_cffi() -> None:
    secret = b"htsev-pow-7-5942859575" + b"42"
    native = hash_secret_raw(
        secret=secret,
        salt=SALT,
        time_cost=TIME_COST,
        memory_cost=MEMORY_KIB,
        parallelism=PARALLELISM,
        hash_len=HASH_LEN,
        type=Type.ID,
    )
    script = r"""
import fs from "node:fs";
import setupWasm from "./src/htsev/web/argon2id/lib/setup.js";

const wasm = fs.readFileSync("./src/htsev/web/argon2id/dist/no-simd.wasm");
const compiled = await WebAssembly.compile(wasm);
const hash = await setupWasm(
  () => { throw new Error("simd disabled"); },
  (importObject) => WebAssembly.instantiate(compiled, importObject),
);
const secret = new Uint8Array(JSON.parse(process.env.ARGON2_SECRET));
const salt = new Uint8Array(JSON.parse(process.env.ARGON2_SALT));
const digest = hash({
  password: secret,
  salt,
  parallelism: 1,
  passes: 1,
  memorySize: 8192,
  tagLength: 32,
});
process.stdout.write(JSON.stringify([...digest]));
"""
    completed = subprocess.run(
        [
            "node",
            "--input-type=module",
            "--eval",
            script,
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "ARGON2_SECRET": json.dumps(list(secret)), "ARGON2_SALT": json.dumps(list(SALT))},
    )
    assert bytes(json.loads(completed.stdout)) == native
