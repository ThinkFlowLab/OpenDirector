import Ajv2020 from 'ajv/dist/2020';
import addFormats from 'ajv-formats';
import schema from '@opendirector/contracts/schema';

const validator = new Ajv2020({strict: true, strictTypes: false, strictRequired: false,
  allErrors: true, validateFormats: true});
addFormats(validator);
validator.addSchema(schema);

export function checked<T>(definition: string, value: unknown): T {
  const validate = validator.getSchema(`${schema.$id}#/$defs/${definition}`);
  if (!validate) throw new Error(`未知响应契约：${definition}`);
  if (!validate(value)) throw new Error('本机响应格式不符合约定，请检查版本是否一致。');
  return value as T;
}
