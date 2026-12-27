import type { ActionItem } from './action-items'

export interface ImportType {
  // What the server knows it by; the label is translated
  type: string
  label: string
  fields: string[]
  // The field that names the entity
  main: string
}

export function importTypes(actionItems: ActionItem[]): ImportType[] {
  const items = actionItems.flatMap((item) => item.children ?? [item])
  // Some types are in several categories
  const byType = new Map(items.map((item) => [item.type, item]))
  return [...byType.values()].map(({ type, label, fields, label_key }) => ({
    type,
    label,
    fields: fields.map((field) => field.name).filter((name) => name !== 'label'),
    main: label_key
  }))
}

export function findImportType(types: ImportType[], type: string): ImportType | undefined {
  return types.find((item) => item.type.toLowerCase() === type.toLowerCase())
}

/** The values that the new type has too; its main field must not stay empty. */
export function dataForType(
  type: ImportType | undefined,
  data: Record<string, unknown>,
  nodeLabel: string
): Record<string, unknown> {
  const kept = Object.fromEntries((type?.fields ?? []).map((name) => [name, data[name] ?? '']))
  if (type && !kept[type.main]) kept[type.main] = nodeLabel
  return { ...kept, nodeLabel }
}
