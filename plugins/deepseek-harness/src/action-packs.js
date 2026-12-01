import { buildCreateGeneration, buildSubmitCommand, imageOutputParameters, intentFingerprint, requireUuid, requireString, uuid5 } from './operations.js'
import { HttpError, InputError, UnknownOperationError } from './errors.js'
import { mediaDetails, resultMediaDetails } from './presentation.js'
import { resultVersionInfo } from './versions.js'

const TAG = 'dsh-action-pack'
const LIMIT = 128 * 1024 * 1024
const EXTENSIONS = { 'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp', 'image/gif': 'gif',
  'image/avif': 'avif', 'video/mp4': 'mp4', 'video/webm': 'webm', 'video/quicktime': 'mov', 'audio/wav': 'wav', 'audio/mpeg': 'mp3' }

function packNodes(snapshot, packId) {
  const group = snapshot.canvasItems.find(item => item.id === packId && item.kind === 'group' && item.tags?.includes(TAG))
  if (!group) throw new InputError('pack.missing')
  const specs = new Map(snapshot.generationSpecs.map(spec => [spec.id, spec]))
  const nodes = snapshot.canvasItems.filter(item => item.parentId === packId
    && item.binding?.role === 'generation' && ['image', 'video'].includes(item.kind)
    && specs.has(item.binding.objectRef?.id))
    .sort((a, b) => a.position.y - b.position.y || a.position.x - b.position.x || a.id.localeCompare(b.id))
  return { group, nodes, specs }
}

export function packState(snapshot, packId, canRetry) {
  const { group, nodes, specs } = packNodes(snapshot, packId)
  const metadata = new Map((snapshot.assets ?? []).map(asset => [asset.id, asset.metadata]))
  const versions = resultVersionInfo(snapshot)
  const detailsFor = resultMediaDetails(snapshot)
  const actions = nodes.map(item => {
    const spec = specs.get(item.binding.objectRef.id)
    const jobs = snapshot.jobs.filter(job => job.inputSnapshot.spec.id === spec.id)
    const active = jobs.find(job => ['queued', 'running'].includes(job.status))
    const latest = jobs.at(-1)
    const results = snapshot.results.filter(result => result.specId === spec.id).map(result => ({
      resultId: result.id, assetId: result.asset.assetId, kind: result.asset.kind,
      selected: result.id === spec.currentResultId,
      ...(versions.get(result.id) ?? {}),
      details: detailsFor(result),
    }))
    const reference = snapshot.references.find(ref => ref.targetSpecId === spec.id && ref.active !== false && ref.source?.assetId)
    return {
      itemId: item.id, specId: spec.id, name: item.title || spec.kind, prompt: spec.prompt, kind: spec.kind,
      revision: spec.revision, selectedResultId: spec.currentResultId,
      status: active?.status ?? latest?.status ?? 'not_started',
      jobs: jobs.map(job => ({ jobId: job.id, status: job.status, category: job.errorDetails?.category,
        cancelRequested: job.cancelRequested, remoteCancellation: job.remoteCancellation })),
      canRevise: !active,
      canGenerate: !active && (!latest || latest.status === 'succeeded' || canRetry(latest)),
      results,
      ...(reference && { reference: { assetId: reference.source.assetId, kind: reference.source.kind,
        details: mediaDetails(metadata.get(reference.source.assetId)) } }),
    }
  })
  return { projectId: snapshot.project.id, projectName: snapshot.project.name, packId, title: group.title,
    actions, selectedCount: actions.filter(action => action.selectedResultId && action.results.some(r => r.selected)).length,
    active: actions.some(action => ['queued', 'running'].includes(action.status)),
    missingCount: actions.filter(action => !action.jobs.length).length }
}

function validatePlan(input) {
  const title = requireString(input.title, 'title').trim()
  const shared = typeof input.sharedPrompt === 'string' ? input.sharedPrompt.trim() : ''
  if (!title || title.length > 100 || shared.length > 4000 || !Array.isArray(input.actions)
    || input.actions.length < 1 || input.actions.length > 6) throw new InputError('pack.plan')
  const names = new Set()
  const actions = input.actions.map(value => {
    const name = typeof value?.name === 'string' ? value.name.trim() : ''
    const prompt = typeof value?.prompt === 'string' ? value.prompt.trim() : ''
    const key = name.normalize('NFKC').toLowerCase()
    if (!name || name.length > 80 || !prompt || prompt.length > 4000 || names.has(key)) throw new InputError('pack.plan')
    names.add(key)
    return { name, prompt: [shared, prompt].filter(Boolean).join('\n\n') }
  })
  return { title, actions }
}

function packItemIds(input) {
  if (!Array.isArray(input.itemIds) || !input.itemIds.length || input.itemIds.length > 6) throw new InputError('pack.plan')
  const ids = input.itemIds.map(id => requireUuid(id, 'itemIds').toLowerCase())
  if (new Set(ids).size !== ids.length) throw new InputError('pack.plan')
  return ids
}

function generationIntent(packId, ids, redo) {
  return intentFingerprint(['generate', packId, [...ids].sort(), redo])
}

async function packGeneration(input, packId, snapshot, io, execute, first) {
  const { nodes, specs } = packNodes(snapshot, packId)
  const selected = packItemIds(input)
  const items = nodes.filter(item => selected.includes(item.id))
  if (items.length !== selected.length) throw new InputError('pack.missing')
  const fingerprint = generationIntent(packId, selected, input.redo === true)
  const firstCommand = uuid5(input.operationId, 'pack.generate')
  const childCommand = id => uuid5(input.operationId, 'action:' + id)
  async function readReceipt(id) {
    try { return await io.receipt(id) }
    catch (cause) { throw new UnknownOperationError({ projectId: input.projectId, operationId: id, cause }) }
  }
  const accepted = []
  const result = (status, code) => ({ status, packId, jobIds: accepted, ...(code && { code }) })
  let firstItem, missing = false
  try {
    first ??= await readReceipt(firstCommand)
    const fresh = execute && !first
    if (first) {
      if (!first.clientIntentFingerprint) return result('rejected', 'pack.unverified_receipt')
      if (first.clientIntentFingerprint !== fingerprint
        && (execute || input.redo != null || first.clientIntentFingerprint !== generationIntent(packId, selected, true))) {
        return result('rejected', 'command_conflict')
      }
      if (first.status === 'rejected') return result('rejected', first.issues?.[0]?.code)
      firstItem = snapshot.jobs.find(job => first.jobIds?.includes(job.id))?.originItemId
      if (!selected.includes(firstItem)) return result('unknown')
    } else if (fresh) {
      const legacyJob = snapshot.jobs.some(job => job.originItemId && job.id === uuid5(childCommand(job.originItemId), 'job'))
      if (legacyJob) return result('rejected', 'pack.unverified_receipt')
      const legacy = await Promise.all(items.map(item => readReceipt(childCommand(item.id))))
      if (legacy.some(Boolean)) return result('rejected', 'pack.unverified_receipt')
    }
    for (const item of items) {
      const prior = item.id === firstItem ? first : fresh ? null : await readReceipt(childCommand(item.id))
      if (prior) {
        if (execute && !prior.clientIntentFingerprint) return result('rejected', 'pack.unverified_receipt')
        if (first && prior.clientIntentFingerprint !== first.clientIntentFingerprint) return result('rejected', 'command_conflict')
        if (prior.status === 'rejected') return result('rejected', prior.issues?.[0]?.code)
        accepted.push(...(prior.jobIds ?? []))
        continue
      }
      if (!execute) { missing = true; continue }
      const spec = specs.get(item.binding.objectRef.id)
      const jobs = snapshot.jobs.filter(job => job.inputSnapshot.spec.id === spec.id)
      const latest = jobs.at(-1)
      if (jobs.some(job => ['queued', 'running'].includes(job.status))) continue
      if (latest && (!input.redo || (latest.status !== 'succeeded' && !io.canRetry(latest)))) continue
      const command = buildSubmitCommand({ projectId: input.projectId, operationId: first ? childCommand(item.id) : firstCommand,
        specId: spec.id, originItemId: item.id, expectedSpecRevision: spec.revision, expectedItemRevision: item.revision,
        ...(latest && io.canRetry(latest) && { previousJobId: latest.id }) })
      const receipt = await execute({ ...command, clientIntentFingerprint: fingerprint })
      if (!receipt.clientIntentFingerprint) return result('unknown')
      if (receipt.clientIntentFingerprint !== fingerprint) return result('rejected', 'command_conflict')
      if (receipt.status !== 'accepted') return result('rejected', receipt.issues?.[0]?.code ?? 'unavailable')
      first ??= receipt
      accepted.push(...receipt.jobIds)
    }
  } catch (error) {
    if (error instanceof HttpError && error.status === 422 && error.code === 'invalid_input') {
      return result('rejected', 'pack.command_invalid')
    }
    if (error instanceof HttpError && error.code === 'command_conflict') return result('rejected', error.code)
    if (error instanceof UnknownOperationError) return result('unknown')
    throw error
  }
  if (!execute) return result(missing ? 'unknown' : 'applied')
  return result(accepted.length ? 'accepted' : 'noop')
}

function revisionIntent(packId, itemId, input) {
  const prompt = requireString(input.prompt, 'prompt').trim()
  if (!prompt || Array.from(prompt).length > 20000) throw new InputError('pack.plan')
  if (!Number.isInteger(input.expectedSpecRevision) || input.expectedSpecRevision < 1) {
    throw new InputError('input.positiveInteger', { field: 'expectedSpecRevision' })
  }
  return { action: 'revise', packId, itemId, expectedSpecRevision: input.expectedSpecRevision, prompt }
}

async function revisionCheck(input, snapshot, packId, io) {
  const ids = packItemIds(input)
  if (ids.length !== 1) throw new InputError('pack.plan')
  const itemId = ids[0].toLowerCase()
  const { nodes } = packNodes(snapshot, packId)
  const item = nodes.find(node => node.id === itemId)
  if (!item) throw new InputError('pack.missing')
  const commandId = uuid5(input.operationId, 'pack.revise')
  const receipt = await io.receipt(commandId)
  if (!receipt) return io.receipt(uuid5(input.operationId, 'action.revise:' + itemId))
  const matches = original => receipt.clientIntentFingerprint === intentFingerprint(revisionIntent(packId, itemId, original))
  if (input.prompt != null || input.expectedSpecRevision != null) return matches(input) ? receipt : null
  if (!receipt.changed?.length) return { status: 'unknown', recordedStatus: receipt.status }
  return receipt.changed.some(version => version.objectType === 'generation_spec' && version.id === item.binding.objectRef.id)
    ? receipt : null
}

async function writePack(io, projectId, packId, commandId, intent, build, legacyId) {
  const fingerprint = intentFingerprint(intent)
  function outcome(receipt) {
    if (!receipt.clientIntentFingerprint) throw new InputError('pack.unverified_receipt')
    if (receipt.clientIntentFingerprint !== fingerprint) throw new InputError('command_conflict')
    return { status: receipt.status, packId, code: receipt.issues?.[0]?.code }
  }
  async function prior() {
    try { return await io.receipt(commandId) ?? (legacyId && await io.receipt(legacyId)) }
    catch (cause) { throw new UnknownOperationError({ projectId, operationId: commandId, cause }) }
  }
  const existing = await prior()
  if (existing) return outcome(existing)
  return io.edit(async (snapshot, execute) => {
    let receipt
    try {
      const command = await build(snapshot)
      receipt = await execute({ ...command, projectId, commandId, clientIntentFingerprint: fingerprint })
    } catch (error) {
      if (error instanceof InputError || error.code === 'command_conflict') {
        const concurrent = await prior()
        if (concurrent) return outcome(concurrent)
      }
      if (error instanceof HttpError && error.status === 422 && error.code === 'invalid_input') {
        throw new InputError('pack.command_invalid')
      }
      throw error
    }
    return outcome(receipt)
  })
}

export async function actionPackRequest(input, io) {
  const action = input.action ?? 'get'
  if (!['list', 'get', 'check', 'prepare', 'generate', 'revise'].includes(action)) throw new InputError('pack.action')
  if (input.redo != null && typeof input.redo !== 'boolean') throw new InputError('pack.plan')
  if (action === 'list') {
    const snapshot = await io.read()
    const packs = snapshot.canvasItems.filter(item => item.kind === 'group' && item.tags?.includes(TAG))
      .map(item => ({ packId: item.id, title: item.title, actionCount: 0, selectedCount: 0 }))
    const groups = new Map(packs.map(pack => [pack.packId, pack]))
    const specs = new Map(snapshot.generationSpecs.map(spec => [spec.id, spec]))
    const results = new Map(snapshot.results.map(result => [result.id, result]))
    for (const item of snapshot.canvasItems) {
      const group = groups.get(item.parentId)
      const spec = item.binding?.role === 'generation' && specs.get(item.binding.objectRef?.id)
      if (!group || !spec || !['image', 'video'].includes(item.kind)) continue
      group.actionCount++
      if (results.get(spec.currentResultId)?.specId === spec.id) group.selectedCount++
    }
    return { projectId: input.projectId, packs }
  }
  const operationId = input.operationId == null ? null : requireUuid(input.operationId, 'operationId')
  if (input.packId == null && !operationId) throw new InputError('input.uuid', { field: 'packId' })
  const packId = action === 'prepare' || input.packId == null ? uuid5(operationId, 'action-pack') : requireUuid(input.packId, 'packId').toLowerCase()
  if (action === 'get' || action === 'check') {
    const snapshot = await io.read()
    const exists = snapshot.canvasItems.some(item => item.id === packId && item.tags?.includes(TAG))
    let status = 'applied', code
    if (action === 'check' && operationId && (input.packAction === 'prepare' || (!input.packAction && !input.packId))) {
      if (packId !== uuid5(operationId, 'action-pack')) throw new InputError('pack.missing')
      const receipt = await io.receipt(uuid5(operationId, 'pack.prepare'))
      status = receipt?.status ?? 'unknown'
      code = receipt?.issues?.[0]?.code
    }
    if (!exists && action === 'check') return { status: code ? status : 'unknown', projectId: input.projectId, packId,
      found: false, ...(code && { code }) }
    if (action === 'check' && input.packAction === 'revise') {
      const receipt = await revisionCheck(input, snapshot, packId, io)
      if (receipt?.recordedStatus) return { ...packState(snapshot, packId, io.canRetry), status: 'unknown',
        recordedStatus: receipt.recordedStatus, found: true }
      status = receipt?.status ?? 'unknown'
      code = receipt?.issues?.[0]?.code
    }
    if (action === 'check' && input.packAction === 'generate') {
      return { ...packState(snapshot, packId, io.canRetry), ...await packGeneration(input, packId, snapshot, io), found: true }
    }
    return { ...packState(snapshot, packId, io.canRetry), status, found: true, ...(code && { code }) }
  }
  if (!operationId) throw new InputError('input.uuid', { field: 'operationId' })
  if (action === 'prepare') {
    const plan = validatePlan(input)
    const modelId = requireUuid(input.modelConfigId, 'modelConfigId').toLowerCase()
    const resultId = requireUuid(input.sourceResultId, 'sourceResultId').toLowerCase()
    const output = input.output == null ? null : {
      size: requireString(input.output.size, 'size'), aspectRatio: requireString(input.output.aspectRatio, 'aspectRatio'),
    }
    const duration = input.durationSeconds ?? null
    if (duration !== null && (!Number.isFinite(duration) || duration <= 0)) throw new InputError('creation.video_duration')
    const intent = [action, resultId, modelId, plan, output, duration]
    return writePack(io, input.projectId, packId, uuid5(operationId, 'pack.prepare'), intent, async snapshot => {
      if (snapshot.canvasItems.some(item => item.id === packId)) throw new InputError('command_conflict')
      const models = await io.models()
      const model = models.find(model => model.id === modelId)
      if (!model || !['image', 'video'].includes(model.kind)
        || (model.kind === 'image' ? !(model.maxImages >= 1) : !model.videoChoices?.first_frame)) throw new InputError('pack.model')
      let parameters
      if (model.kind === 'image') {
        if (duration !== null) throw new InputError('creation.video_duration')
        parameters = imageOutputParameters(model.imageOutputs, output)
      } else {
        if (output) throw new InputError('creation.output')
        const video = model.videoChoices.first_frame
        const durationSeconds = duration ?? video.defaultDuration
        if (durationSeconds != null && !video.durations.includes(durationSeconds)) throw new InputError('creation.video_duration')
        parameters = { videoMode: 'first_frame', resolution: video.resolution,
          ...(durationSeconds != null && { durationSeconds }) }
      }
      if (plan.actions.some(action => Array.from(action.prompt).length > Math.min(model.maxPromptCharacters ?? 20000, 20000))) {
        throw new InputError('pack.plan')
      }
      const source = snapshot.results.find(result => result.id === resultId)?.asset
      if (source?.kind !== 'image') throw new InputError('result.candidate_missing')
      const right = snapshot.canvasItems.filter(item => item.parentId == null)
        .reduce((x, item) => Math.max(x, item.position.x + item.width + 48), 0)
      const operations = [{ type: 'canvas.show', payload: { item: {
        id: packId, projectId: input.projectId, kind: 'group', title: plan.title, tags: [TAG],
        position: { x: right, y: 0 }, width: 1184, height: Math.ceil(plan.actions.length / 3) * 340 + 64,
        binding: { role: 'container' },
      } } }]
      plan.actions.forEach((action, index) => {
        const { command } = buildCreateGeneration({
          projectId: input.projectId, operationId: uuid5(operationId, 'action.' + index),
          kind: model.kind, modelConfigId: model.id, prompt: action.prompt, parameters,
          position: { x: 24 + (index % 3) * 384, y: 48 + Math.floor(index / 3) * 340 },
          references: [{ binding: 'pinned', role: model.kind === 'video' ? 'first_frame' : 'reference', order: 0, source }],
        })
        const { spec, item, references } = command.payload
        item.parentId = packId
        item.title = action.name
        operations.push({ type: 'generationSpec.create', payload: { spec } },
          { type: 'canvas.show', payload: { item } },
          ...references.map(reference => ({ type: 'reference.add', payload: { reference } })))
      })
      return { type: 'creation.batch', expectedVersions: [], payload: { operations } }
    })
  }
  if (action === 'revise') {
    const itemId = requireUuid(input.itemId, 'itemId').toLowerCase()
    const intent = revisionIntent(packId, itemId, input)
    return writePack(io, input.projectId, packId, uuid5(operationId, 'pack.revise'), intent, snapshot => {
      const { nodes, specs } = packNodes(snapshot, packId)
      const item = nodes.find(item => item.id === itemId)
      if (!item) throw new InputError('pack.missing')
      const spec = specs.get(item.binding.objectRef.id)
      if (spec.revision !== input.expectedSpecRevision) throw new InputError('revision_conflict')
      if (snapshot.jobs.some(job => job.inputSnapshot.spec.id === spec.id && ['queued', 'running'].includes(job.status))) {
        throw new InputError('pack.active')
      }
      return { type: 'generationSpec.update',
        expectedVersions: [{ objectType: 'generation_spec', id: spec.id, revision: spec.revision }],
        payload: { spec: { ...spec, prompt: intent.prompt } } }
    }, uuid5(operationId, 'action.revise:' + itemId))
  }
  if (action !== 'generate') throw new InputError('pack.action')
  let first
  try { first = await io.receipt(uuid5(operationId, 'pack.generate')) }
  catch { return { status: 'unknown', packId, jobIds: [] } }
  if (first) {
    const checked = await packGeneration({ ...input, redo: input.redo === true }, packId, await io.read(), io, null, first)
    if (checked.status !== 'unknown') return { ...checked, status: checked.status === 'applied' ? 'accepted' : checked.status }
  }
  return io.edit((snapshot, execute) => packGeneration(input, packId, snapshot, io, execute, first))
}

export async function actionPackArchive(input, io) {
  const snapshot = await io.read()
  const pack = packState(snapshot, input.packId, io.canRetry)
  if (!pack.actions.length || pack.selectedCount !== pack.actions.length) throw new InputError('pack.incomplete')
  const assets = new Map(snapshot.assets.map(asset => [asset.id, asset]))
  const files = pack.actions.map((action, index) => {
    const result = snapshot.results.find(result => result.id === action.selectedResultId && result.specId === action.specId)
    const asset = result && assets.get(result.asset.assetId)
    const extension = EXTENSIONS[asset?.metadata?.mimeType]
    if (!asset || !extension) throw new InputError('pack.export')
    const safeName = action.name.replace(/[<>:"/\\|?*\x00-\x1f]/g, '-').slice(0, 60).replace(/[ .]+$/g, '') || 'action'
    const filename = String(index + 1).padStart(2, '0') + '-' + safeName + '.' + extension
    const job = snapshot.jobs.find(job => job.id === result.jobId)
    return { filename, assetId: asset.id, size: asset.metadata.size, kind: asset.kind,
      manifest: { name: action.name, file: filename, resultId: result.id, jobId: result.jobId,
        description: job?.inputSnapshot?.spec?.prompt ?? action.prompt,
        model: job?.inputSnapshot?.model?.modelId, fingerprint: asset.fingerprint } }
  })
  const manifest = { version: 1, project: pack.projectName, pack: pack.title,
    actions: files.map(file => file.manifest) }
  const description = new TextEncoder().encode(JSON.stringify(manifest, null, 2) + '\n')
  if (description.length + files.reduce((sum, file) => sum + (file.size ?? 0), 0) > LIMIT) throw new InputError('pack.too_large')
  async function* entries() {
    yield { name: 'manifest.json', data: description }
    for (const file of files) {
      const media = await io.media(file.assetId, file.kind)
      yield { name: file.filename, data: media.body }
    }
  }
  return { entries: entries(), filename: 'action-pack-' + input.packId.slice(0, 8) + '.zip', maxBytes: LIMIT }
}
