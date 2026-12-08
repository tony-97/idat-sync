import { defineConfig } from "vite";
import solidPlugin from "@solidjs/vite-plugin";
import tailwindcss from "@tailwindcss/vite";
import { viteSingleFile } from "vite-plugin-singlefile";

export default defineConfig(({ isSsrBuild }) => ({
  plugins: isSsrBuild
    ? [solidPlugin({ ssr: true }), tailwindcss()]
    : [solidPlugin({ ssr: true }), tailwindcss(), viteSingleFile()],
  build: isSsrBuild
    ? {
        target: "es2022",
        outDir: "dist-ssr",
        emptyOutDir: true,
        ssr: "src/entry-server.tsx",
      }
    : {
        target: "es2022",
        outDir: "../src/idat_sync/ui",
        emptyOutDir: false,
        assetsInlineLimit: 100_000_000,
        cssCodeSplit: false,
      },
}));
