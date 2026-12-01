export function copySorted<T>(values: readonly T[], compare: (a: T, b: T) => number): T[] {
  return typeof values.toSorted === 'function'
    ? values.toSorted(compare)
    : Array.from(values).sort(compare)
}

export function copyReversed<T>(values: readonly T[]): T[] {
  return typeof values.toReversed === 'function'
    ? values.toReversed()
    : Array.from(values).reverse()
}
