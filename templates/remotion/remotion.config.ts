import { Config } from "@remotion/cli/config";
import path from "path";

// Replaced by scaffold.py:
const TEMP_ROOT = "__TEMP_ROOT__";

Config.setVideoImageFormat("jpeg");
Config.setConcurrency(4);
Config.setCodec("h264");
Config.setCrf(18);
Config.setPixelFormat("yuv420p");
Config.setOverwriteOutput(true);
Config.setOutputLocation(path.join(TEMP_ROOT, "remotion-out"));

// Bundle / browser caches (off C:\)
process.env.REMOTION_BUNDLE_CACHE_DIR = path.join(TEMP_ROOT, "remotion-bundle");
process.env.REMOTION_BROWSER_CACHE_DIR = path.join(TEMP_ROOT, "remotion-browser");
