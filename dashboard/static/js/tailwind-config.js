/* Theme for the vendored Tailwind runtime build; must load right after it. */
tailwind.config = {
    darkMode: 'class',
    theme: {
        extend: {
            colors: {
                app: {
                    bg: '#141725',
                    nav: '#1B1F30',
                    sidebar: '#1A1E2F',
                    editorBg: '#0D1117',
                    panelBg: '#1B1F30',
                    accent: '#138a7c',
                    text: '#9CA3AF',
                    textLight: '#E5E7EB',
                    border: '#2A3047',
                    tabBg: '#121521',
                    tabActive: '#1B1F30'
                },
                syntax: {
                    punctuation: '#89DDFF',
                    keyword: '#C792EA',
                    string: '#C3E88D',
                    variable: '#F07178',
                    property: '#82AAFF',
                    comment: '#546E7A',
                    tag: '#FF5370',
                    attr: '#C792EA'
                }
            },
            fontFamily: {
                sans: ['Outfit', 'ui-sans-serif', 'system-ui', '-apple-system', 'BlinkMacSystemFont', 'Segoe UI', 'Roboto', 'Helvetica Neue', 'Arial', 'sans-serif'],
                mono: ['JetBrains Mono', 'Menlo', 'Monaco', 'Consolas', 'Liberation Mono', 'Courier New', 'monospace'],
            }
        }
    }
};
