    tailwind.config = {
    theme: {
      extend: {
        colors: {
          // "Pencil | Penpot Design System" — tokens extraídos del .penpot
          // d.color.* (tema oscuro, default) · l.color.* (tema claro, toggle)
          paper: 'rgb(var(--c-paper) / <alpha-value>)',        // d/l .background.primary
          surface: 'rgb(var(--c-surface) / <alpha-value>)',    // d/l .background.tertiary
          sunken: 'rgb(var(--c-sunken) / <alpha-value>)',      // .background.secondary
          inset: 'rgb(var(--c-inset) / <alpha-value>)',        // .background.quaternary
          ink: 'rgb(var(--c-ink) / <alpha-value>)',            // .foreground.primary
          muted: 'rgb(var(--c-muted) / <alpha-value>)',        // .foreground.secondary
          borderline: 'rgb(var(--c-borderline) / <alpha-value>)',
          onaccent: 'rgb(var(--c-on-accent) / <alpha-value>)',
          hairline: 'rgb(var(--c-hairline) / <alpha-value>)',
          // acento: carmesí original del prototipo #9E1B1E (dark + light)
          crimson: {
            DEFAULT: 'rgb(var(--c-accent) / <alpha-value>)',
            dark: 'rgb(var(--c-accent-hover) / <alpha-value>)',   // #7A1315
            tint: 'rgb(var(--c-accent-tint) / <alpha-value>)',    // #FDF3F3
          },
          // Status colors del design system
          success: 'rgb(var(--c-success) / <alpha-value>)',    // #2d9f8f
          info: 'rgb(var(--c-info) / <alpha-value>)',          // #0e9be9
          warning: 'rgb(var(--c-warning) / <alpha-value>)',    // #fe4811
          error: 'rgb(var(--c-error) / <alpha-value>)',        // #c80857
          tertiary: 'rgb(var(--c-tertiary) / <alpha-value>)',  // #00d1b8
        },
        fontFamily: {
          // Escala tipográfica del .penpot: Work Sans
          // Display 36/400 · Title L 24 · Headline M 16 · Headline S 12/500
          // Body L 16 · Body M 14 · Body S 12
          serif: ['"Work Sans"', 'Georgia', 'serif'],
          sans: ['"Work Sans"', '-apple-system', 'BlinkMacSystemFont', 'sans-serif'],
          mono: ['"JetBrains Mono"', 'monospace'],
        }
      }
    }
  }
  
