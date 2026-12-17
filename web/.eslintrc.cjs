module.exports = {
  root: true,
  env: { browser: true, es2022: true, node: true },
  extends: [
    'eslint:recommended',
    'plugin:vue/vue3-recommended',
    '@vue/typescript/recommended',
  ],
  parserOptions: { ecmaVersion: 'latest', sourceType: 'module' },
  rules: {
    // 项目历史代码里存在少量内联样式与 any，先告警不阻断，后续迭代逐步收敛。
    'vue/multi-word-component-names': 'off',
    'vue/max-attributes-per-line': 'off',
    'vue/singleline-html-element-content-newline': 'off',
    '@typescript-eslint/no-explicit-any': 'warn',
    'no-undef': 'off',
  },
  ignorePatterns: ['dist/', 'node_modules/', '*.tsbuildinfo', 'coverage/'],
}
