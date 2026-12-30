import { t } from '@/i18n'

// The remarks of flowsint-himera that carry values. The words are in ru.json, a
// remark that is not known is shown as it is.
const REMARKS: [RegExp, string][] = [
  [
    /^contains (?<n>\d+) Cyrillic look-alike character\(s\); Latin form needs review$/,
    'Cyrillic letters among the Latin ones: {{n}}. Check the value.'
  ],
  [/^downgraded to candidate: (?<remark>.+)$/, 'only a candidate: {{remark}}'],
  [/^(?<name>inn|ogrn): (?<remark>.+)$/, '{{name}}: {{remark}}'],
  [
    /^page (?<page>\d+) outside record pages (?<from>\d+)-(?<to>\d+)$/,
    'page {{page}} is outside of the record, pages {{from}}-{{to}}'
  ],
  [
    /^model normalisation '(?<value>.*)' differs from format check$/,
    'the model wrote it another way: {{value}}'
  ],
  [
    /^record (?<record>\S+) may continue beyond page (?<page>\d+)$/,
    'Record {{record}} may go on after page {{page}}.'
  ],
  [
    /^records (?<part>.+): response truncated, records may be missing$/,
    'Pages {{part}}: the answer was cut, some records may be missing.'
  ],
  [
    /^entities (?<part>.+): response truncated, entities may be missing$/,
    'Records {{part}}: the answer was cut, some entities may be missing.'
  ],
  [/^records (?<part>.+): model returned no records$/, 'Pages {{part}}: no records found.'],
  [
    /^records (?<part>.+): response hit the token limit, retrying as .+$/,
    'Pages {{part}}: the answer was too long, asked again in parts.'
  ],
  [
    /^entities (?<part>.+): response hit the token limit, retrying in two batches$/,
    'Records {{part}}: the answer was too long, asked again in parts.'
  ],
  [
    /^Processing budget exceeded: spent \$(?<spent>[\d.]+), .*$/s,
    'The limit of the cost is reached, spent ${{spent}}. HIMERA_MAX_COST_USD sets it.'
  ],
  [
    /^Model '(?<model>.+)' is not available on OpenRouter$/,
    'OpenRouter has no model {{model}}. HIMERA_MODEL sets it.'
  ]
]

/** A remark or an error of the analysis in the language of the interface. */
export function himeraMessage(text: string): string {
  // Errors begin with the name of the exception
  const message = text.replace(/^\w+(Error|Exception): /, '')
  for (const [pattern, words] of REMARKS) {
    const values = pattern.exec(message)?.groups
    if (!values) continue
    const { remark, ...rest } = values
    return t(words, remark ? { ...rest, remark: himeraMessage(remark) } : rest)
  }
  return t(message)
}
