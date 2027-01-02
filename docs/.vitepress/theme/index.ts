import DefaultTheme from 'vitepress/theme'
import type { Theme } from 'vitepress'
import CardGrid from './components/CardGrid.vue'
import DocCard from './components/DocCard.vue'
import BadgeTag from './components/BadgeTag.vue'
import InstallBar from './components/InstallBar.vue'
import './style.css'

export default {
  extends: DefaultTheme,
  enhanceApp({ app }) {
    app.component('CardGrid', CardGrid)
    app.component('DocCard', DocCard)
    app.component('BadgeTag', BadgeTag)
    app.component('InstallBar', InstallBar)
  },
} satisfies Theme
