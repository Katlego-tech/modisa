// amazon-cognito-identity-js depends on buffer@4, which reads the Node name `global` when it
// loads. Browsers only have globalThis, so alias it before the library is imported.
const scope = globalThis as typeof globalThis & { global?: typeof globalThis };
scope.global ??= globalThis;
