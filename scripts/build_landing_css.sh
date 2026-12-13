#!/bin/sh
# Regenerate the landing page's Tailwind utilities from its HTML and scripts.
set -eu
cd "$(dirname "$0")/.."

build_dir=$(mktemp -d)
trap 'rm -r -- "$build_dir"' EXIT HUP INT TERM

cat > "$build_dir/input.css" <<'CSS'
@tailwind base;
@tailwind components;
@tailwind utilities;
CSS

cat > "$build_dir/tailwind.config.cjs" <<'JS'
module.exports = {
    darkMode: 'class',
    theme: {
        extend: {
            colors: {
                rmcti: {
                    navy: '#0b1a30',
                    blue: '#004b87',
                    gold: '#9e6429',
                    red: '#b81d24',
                    light: '#f8f9fa',
                    dark: '#121212'
                }
            },
            fontFamily: {
                sans: ['Inter', 'Segoe UI', 'sans-serif']
            }
        }
    }
};
JS

npx --yes tailwindcss@3.4.17 \
    --config "$build_dir/tailwind.config.cjs" \
    --content './frontend/index.html,./frontend/js/landing-downloads.js' \
    --input "$build_dir/input.css" \
    --output frontend/css/landing-tailwind.css --minify
