import { Config } from "@remotion/cli/config";
import path from "path";

// Replaced by scaffold.py:
const TEMP_ROOT = "__TEMP_ROOT__";

Config.setVideoImageFormat("jpeg");
Config.setConcurrency(4);
Config.setCodec("h264");
// Note: do NOT call Config.setCrf() or Config.setPixelFormat() here — those apply globally
// and crash prores/vp8 alpha renders used by the hybrid (Option B) overlay pass. The CLI
// passes --crf=18 and --pixel-format=yuv420p explicitly for the h264 (Option A) render.
Config.setOverwriteOutput(true);
Config.setOutputLocation(path.join(TEMP_ROOT, "remotion-out"));

// Bundle / browser caches (off C:\)
process.env.REMOTION_BUNDLE_CACHE_DIR = path.join(TEMP_ROOT, "remotion-bundle");
process.env.REMOTION_BROWSER_CACHE_DIR = path.join(TEMP_ROOT, "remotion-browser");
