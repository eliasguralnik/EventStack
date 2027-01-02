import { defineConfig } from 'vitepress'

export default defineConfig({
  title: 'EventStack',
  description:
    'NestJS-inspired modular async Python framework for RPC, HTTP/SSE, WebSocket, gRPC, and event-driven messaging with DI, Guards, DTOs, Rate Limiting, Cron, Metrics, and Studio UI.',
  lang: 'en-US',
  base: '/EventStack/',
  cleanUrls: true,
  lastUpdated: false,

  head: [
    ['link', { rel: 'icon', type: 'image/svg+xml', href: '/EventStack/logo.svg' }],
    ['link', { rel: 'preconnect', href: 'https://fonts.googleapis.com' }],
    ['link', { rel: 'preconnect', href: 'https://fonts.gstatic.com', crossorigin: '' }],
    [
      'link',
      {
        rel: 'stylesheet',
        href: 'https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Roboto+Mono:wght@400;500&display=swap',
      },
    ],
    ['meta', { name: 'theme-color', content: '#18181b' }],
    ['meta', { property: 'og:type', content: 'website' }],
    ['meta', { property: 'og:title', content: 'EventStack v1.0.0 Documentation' }],
    [
      'meta',
      {
        property: 'og:description',
        content:
          'Modular async Python framework for HTTP/SSE, WebSocket, gRPC, and message brokers (MQTT, Kafka, RabbitMQ, Redis, NATS).',
      },
    ],
  ],

  markdown: {
    lineNumbers: true,
    theme: {
      light: 'github-light',
      dark: 'github-dark-default',
    },
  },

  themeConfig: {
    logo: '/logo.svg',
    siteTitle: 'EventStack',

    search: {
      provider: 'local',
      options: {
        detailedView: true,
      },
    },

    outline: {
      level: [2, 3],
      label: 'On this page',
    },

    nav: [
      {
        text: 'Get Started',
        link: '/getting-started/introduction',
        activeMatch: '^/getting-started/',
      },
      {
        text: 'Architecture',
        link: '/architecture/modules',
        activeMatch: '^/architecture/',
      },
      {
        text: 'API & Security',
        link: '/api-security/controllers-and-endpoints',
        activeMatch: '^/api-security/',
      },
      {
        text: 'Transports',
        link: '/transports/http-and-sse',
        activeMatch: '^/transports/',
      },
      {
        text: 'Operations',
        link: '/operations/logging',
        activeMatch: '^/operations/',
      },
      {
        text: 'Studio & CLI',
        link: '/tooling/studio-and-schema',
        activeMatch: '^/tooling/',
      },
      {
        text: 'Reference',
        link: '/reference/exports-and-decorators',
        activeMatch: '^/reference/',
      },
      {
        text: 'v1.0.0',
        items: [
          {
            text: 'PyPI Package',
            link: 'https://pypi.org/project/eventstack/',
          },
          {
            text: 'Changelog',
            link: 'https://github.com/eliasguralnik/EventStack/blob/main/CHANGELOG.md',
          },
          {
            text: 'Report an Issue',
            link: 'https://github.com/eliasguralnik/EventStack/issues',
          },
        ],
      },
    ],

    sidebar: [
      {
        text: 'Get Started',
        collapsed: false,
        items: [
          { text: 'Introduction', link: '/getting-started/introduction' },
          { text: 'Installation & Extras', link: '/getting-started/installation' },
          { text: 'Quickstart', link: '/getting-started/quickstart' },
          { text: 'Configuration & Stages', link: '/getting-started/configuration' },
        ],
      },
      {
        text: 'Architecture & DI',
        collapsed: false,
        items: [
          { text: 'Modules & Encapsulation', link: '/architecture/modules' },
          { text: 'Dependency Injection', link: '/architecture/dependency-injection' },
          { text: 'Scopes, Lifecycle & Cron', link: '/architecture/scopes-and-lifecycle' },
        ],
      },
      {
        text: 'Controllers, DTOs & Security',
        collapsed: false,
        items: [
          { text: 'Controllers & Endpoints', link: '/api-security/controllers-and-endpoints' },
          { text: 'DTOs & Validation', link: '/api-security/dtos-and-validation' },
          { text: 'Exceptions & Mapping', link: '/api-security/exceptions' },
          { text: 'Guards, Auth & Roles', link: '/api-security/guards-and-roles' },
          { text: 'Middleware Pipeline', link: '/api-security/middleware' },
          { text: 'Rate Limiting, CORS & Limits', link: '/api-security/rate-limiting-and-hardening' },
        ],
      },
      {
        text: 'Transports & Messaging',
        collapsed: false,
        items: [
          { text: 'HTTP RPC & Server-Sent Events', link: '/transports/http-and-sse' },
          { text: 'WebSocket & Rooms Hub', link: '/transports/websocket' },
          { text: 'gRPC Server', link: '/transports/grpc' },
          { text: 'Message Brokers & Pub/Sub', link: '/transports/message-brokers' },
        ],
      },
      {
        text: 'Observability & Recipes',
        collapsed: false,
        items: [
          { text: 'Structured Logging & @Log', link: '/operations/logging' },
          { text: 'Health Checks & Prometheus', link: '/operations/health-and-metrics' },
          { text: 'Production Recipes', link: '/operations/recipes' },
        ],
      },
      {
        text: 'Studio, CLI & Testing',
        collapsed: false,
        items: [
          { text: 'EventStack Studio & Schema', link: '/tooling/studio-and-schema' },
          { text: 'CLI & Code Generators', link: '/tooling/cli' },
          { text: 'Testing with TestStack', link: '/tooling/testing' },
        ],
      },
      {
        text: 'API Reference',
        collapsed: false,
        items: [
          { text: 'Exports & Decorators', link: '/reference/exports-and-decorators' },
          { text: 'Config & Transports Schema', link: '/reference/config-and-transports' },
        ],
      },
    ],

    socialLinks: [
      { icon: 'github', link: 'https://github.com/eliasguralnik/EventStack' },
    ],

    docFooter: {
      prev: 'Previous',
      next: 'Next',
    },

    footer: {
      message: 'Released under the MIT License.',
      copyright: 'Copyright © Elias Guralnik · EventStack v1.0.0',
    },
  },
})
