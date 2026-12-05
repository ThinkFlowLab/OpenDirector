import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import test from 'node:test'
import { OpenDirectorClient } from '../src/client.js'
import { uuid5 } from '../src/operations.js'

function fixture(loss) {
  const projectId = randomUUID(), modelConfigId = randomUUID()
  const snapshot = { project: { id: projectId }, generationSpecs: [], canvasItems: [], jobs: [], results: [], assets: [] }
  const receipts = new Map(), commands = [], reads = []
  let submits = 0
  const client = new OpenDirectorClient({ baseUrl: 'http://localhost', requestTimeoutMs: 1000 }, {
    async fetchImpl(url, request) {
      const path = new URL(url).pathname
      reads.push(path)
      if (path === '/api/model-configs') return Response.json([{
        id: modelConfigId, kind: 'image', modelId: 'fixture', protocol: 'openai',
        inputRules: { allowedKinds: ['image'], maxImages: 2, imageOutputs: [{ size: '1024x1024', aspectRatio: '1:1' }] },
      }])
      if (path.endsWith('/open') && ['storage_busy', 'project_open_elsewhere'].includes(loss) && submits === 2) {
        const code = loss
        loss = undefined
        return Response.json({ code }, { status: 409 })
      }
      if (path.endsWith('/open') || (request.method === 'GET' && path.endsWith('/' + projectId))) return Response.json(snapshot)
      if (request.method === 'DELETE') return Response.json({})
      if (path.includes('/receipts/')) {
        if ((loss === 'lookup' && submits === 1) || (loss === 'first-lookup' && submits === 0)) {
          loss = undefined
          throw new Error('Connection lost while checking the next candidate')
        }
        const receipt = receipts.get(path.split('/').at(-1))
        return Response.json(receipt ?? {}, { status: receipt ? 200 : 404 })
      }
      assert.ok(path.endsWith('/commands'), path)
      const command = JSON.parse(request.body)
      commands.push(command)
      if (command.type === 'canvas.createGeneration') {
        const { spec, item } = command.payload
        snapshot.generationSpecs.push({ ...spec, revision: 1, currentResultId: null })
        snapshot.canvasItems.push({ ...item, width: 320, revision: 1 })
        const receipt = { status: 'applied', clientIntentFingerprint: command.clientIntentFingerprint,
          changed: [{ id: spec.id, revision: 1 }, { id: item.id, revision: 1 }] }
        receipts.set(command.commandId, receipt)
        return Response.json(receipt)
      }
      submits++
      if (submits === 1 && loss === 'first-submit') throw new Error('Connection lost before the first job was accepted')
      if (submits === 2 && loss === 'before') throw new Error('Connection lost before acceptance')
      const spec = snapshot.generationSpecs.find(spec => spec.id === command.payload.specId)
      const id = uuid5(command.commandId, 'job')
      snapshot.jobs.push({ id, revision: 1, status: 'queued', batchId: command.payload.batchId,
        originItemId: command.payload.originItemId, inputSnapshot: { spec: structuredClone(spec) } })
      const receipt = { status: 'accepted', jobIds: [id], clientIntentFingerprint: command.clientIntentFingerprint }
      receipts.set(command.commandId, receipt)
      if (submits === 2 && loss === 'after') throw new Error('Acceptance reply lost')
      return Response.json(receipt)
    },
  })
  const input = { projectId, operationId: randomUUID(), kind: 'image', modelConfigId, prompt: 'A quiet studio', candidateCount: 3 }
  return { client, input, snapshot, commands, reads, receipts }
}

test('one creation operation cannot change its candidate count or prompt', async () => {
  for (const originalCount of [2, 1]) {
    const { client, input, snapshot } = fixture()
    const original = { ...input, candidateCount: originalCount }
    await client.startCreation(original)
    const replies = []
    for (const candidateCount of [4, originalCount === 2 ? 1 : 2]) {
      replies.push(await client.startCreation({ ...original, candidateCount }))
    }
    const countAfterResize = snapshot.jobs.length
    const changed = await client.startCreation({ ...original, prompt: 'Different scene' })
    assert.deepEqual([countAfterResize, changed.status, ...replies.map(reply => reply.code)],
      [originalCount, 'rejected', 'command_conflict', 'command_conflict'])
    assert.equal(changed.code, 'command_conflict')
    assert.equal(snapshot.jobs.length, originalCount)
  }
})

for (const loss of ['first-lookup', 'first-submit']) {
  test('an explicit continuation starts member zero after ' + loss, async () => {
    const { client, input, snapshot, commands } = fixture(loss)
    assert.equal((await client.startCreation(input)).acceptedCount, 0)
    const writes = commands.length
    const checked = await client.startCreation({ ...input, check: true })
    assert.equal(commands.length, writes)
    assert.equal(checked.canContinueGroup, true)
    const complete = await client.startCreation({ ...input, continueGroup: true })
    assert.equal(complete.acceptedCount, 3)
    assert.equal(snapshot.jobs.length, 3)
    assert.equal(snapshot.generationSpecs.length, 1)
    assert.equal(snapshot.generationSpecs[0].prompt, input.prompt)
  })
}

test('single creation recovers a saved draft and replays from the receipt alone', async () => {
  const { client, input, snapshot, commands, reads } = fixture('first-submit')
  const original = { ...input, candidateCount: 1 }
  await assert.rejects(client.startCreation(original), { name: 'UnknownOperationError' })
  const writeCount = commands.length
  const checked = await client.startCreation({ ...original, check: true })
  assert.equal(checked.draftSaved, true)
  assert.equal(checked.canContinue, true)
  assert.equal(commands.length, writeCount)
  const changed = await client.startCreation({ ...original, prompt: 'Another prompt', resume: true })
  assert.equal(changed.code, 'command_conflict')
  assert.equal(snapshot.jobs.length, 0)
  const accepted = await client.startCreation({ ...original, resume: true })
  assert.equal(accepted.status, 'accepted')
  const before = reads.length
  assert.equal((await client.startCreation(original)).jobId, accepted.jobId)
  assert.deepEqual(reads.slice(before), [reads[0]])
  assert.equal(snapshot.jobs.length, 1)
})

test('older group receipts remain readable without adding jobs', async () => {
  const { client, input, snapshot, commands, receipts } = fixture()
  const legacyFirst = uuid5(input.operationId, 'candidate.0')
  const jobId = randomUUID()
  snapshot.jobs.push({ id: jobId, batchId: input.operationId })
  receipts.set(uuid5(legacyFirst, 'creation.submit'), { status: 'accepted', jobIds: [jobId] })
  const checked = await client.startCreation({ ...input, check: true })
  assert.equal(checked.jobId, jobId)
  assert.equal(checked.canContinueGroup, undefined)
  assert.equal(checked.code, 'creation.unverified_receipt')
  assert.equal((await client.startCreation({ ...input, continueGroup: true })).code, 'creation.unverified_receipt')
  assert.equal(commands.length, 0)
})

for (const code of ['storage_busy', 'project_open_elsewhere']) test(code + ' pauses only the remaining candidates', async () => {
  const { client, input, snapshot } = fixture(code)
  const partial = await client.startCreation(input)
  assert.equal(partial.acceptedCount, 2)
  assert.equal(partial.code, code)
  assert.equal(partial.groupComplete, false)
  assert.equal(partial.canContinueGroup, true)
  const editedCount = await client.startCreation({ projectId: input.projectId, operationId: input.operationId,
    candidateCount: 4, continueGroup: true })
  assert.equal(editedCount.status, 'rejected')
  assert.equal(snapshot.jobs.length, 2)
  const complete = await client.startCreation({ ...input, continueGroup: true })
  assert.equal(complete.acceptedCount, 3)
  assert.equal(snapshot.jobs.length, 3)
})

for (const loss of ['before', 'after', 'lookup']) {
  test('a candidate group recovers the original operations after a ' + loss + ' interruption', async () => {
    const { client, input, snapshot, commands, reads } = fixture(loss)
    const first = await client.startCreation(input)
    assert.equal(first.status, 'unknown')
    assert.equal(first.groupId, input.operationId)
    assert.equal(first.acceptedCount, 1)
    assert.equal(snapshot.jobs.length, loss === 'after' ? 2 : 1)
    const writes = commands.length
    const beforeRead = reads.length
    const checked = await client.startCreation({
      ...input, check: true,
    })
    assert.equal(checked.status, 'unknown')
    assert.equal(checked.canContinueGroup, true)
    assert.equal(commands.length, writes)
    assert.ok(reads.slice(beforeRead).every(path => path.includes('/receipts/')))
    const complete = await client.startCreation({
      ...input, continueGroup: true,
    })
    assert.equal(complete.status, 'accepted')
    assert.equal(complete.groupComplete, true)
    assert.equal(complete.acceptedCount, 3)
    assert.equal(new Set(snapshot.jobs.map(job => job.id)).size, 3)
    assert.equal(snapshot.canvasItems.length, 1)
    assert.equal(snapshot.generationSpecs.length, 1)
    assert.equal(snapshot.generationSpecs[0].currentResultId, null)
    const submits = commands.filter(command => command.type === 'generation.submit')
    assert.equal(new Set(submits.map(command => command.commandId)).size, 3)
    for (const command of submits) {
      assert.equal(command.payload.batchId, input.operationId)
      assert.equal(command.payload.adoptionPolicy, 'candidate_only')
      assert.equal(command.payload.expectedSpecRevision, 1)
    }
    const beforeReplay = commands.length
    const replay = await client.startCreation(input)
    assert.equal(replay.acceptedCount, 3)
    assert.equal(commands.length, beforeReplay)
    snapshot.jobs.forEach((job, index) => {
      job.status = index === 1 ? 'failed' : 'succeeded'
      job.errorDetails = index === 1 ? { category: 'quota' } : undefined
      if (job.status === 'succeeded') snapshot.results.push({
        id: randomUUID(), jobId: job.id, specId: snapshot.generationSpecs[0].id,
        asset: { assetId: randomUUID(), kind: 'image' },
      })
    })
    const status = await client.creationGroupStatus(input.projectId, input.operationId)
    assert.equal(status.completedCount, 2)
    assert.equal(status.failedCount, 1)
    assert.equal(status.totalCount, 3)
    assert.equal(status.jobs[1].category, 'quota')
    assert.equal(status.results.length, 2)
    assert.equal(status.results.every(result => !result.selected), true)
    assert.equal(commands.length, beforeReplay)
  })
}

test('an unavailable initial receipt keeps the group without claiming a new project', async () => {
  const { client, input, commands } = fixture('first-lookup')
  const result = await client.startCreation({ ...input, projectName: 'New studio' })
  assert.equal(result.status, 'unknown')
  assert.equal(result.groupId, input.operationId)
  assert.equal(result.acceptedCount, 0)
  assert.equal(result.projectCreated, undefined)
  assert.equal(commands.length, 0)
})

test('candidate groups bound task count and stop when the source settings change before continuation', async () => {
  const { client, input, snapshot, commands } = fixture('before')
  for (const candidateCount of [0, 5, 2.5, '3']) {
    await assert.rejects(client.startCreation({ ...input, candidateCount }), { key: 'creation.candidate_count' })
  }
  assert.equal(commands.length, 0)
  await client.startCreation(input)
  snapshot.generationSpecs[0].revision++
  snapshot.generationSpecs[0].prompt = 'Changed in the canvas'
  const reply = await client.startCreation({
    ...input, continueGroup: true,
  })
  assert.equal(reply.status, 'rejected')
  assert.equal(reply.code, 'revision_conflict')
  assert.equal(snapshot.jobs.length, 1)
})
