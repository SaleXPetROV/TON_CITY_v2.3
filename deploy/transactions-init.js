// Run from the private Compose network after the image's first-start setup.
const admin = db.getSiblingDB('admin');
if (!admin.auth(process.env.MONGO_INITDB_ROOT_USERNAME, process.env.MONGO_INITDB_ROOT_PASSWORD)) {
  throw new Error('Mongo authentication failed');
}
let state = admin.runCommand({hello: 1});
if (!state.setName && state.isreplicaset) {
  const started = admin.runCommand({replSetInitiate: {
    _id: 'gramRs', members: [{ _id: 0, host: 'mongo:27017' }]
  }});
  if (!started.ok && started.codeName !== 'AlreadyInitialized') {
    throw new Error('Cannot initialize gramRs');
  }
}
for (let seconds = 0; seconds < 90; seconds += 1) {
  state = admin.runCommand({hello: 1});
  if (state.setName === 'gramRs' && state.isWritablePrimary) quit(0);
  sleep(1000);
}
throw new Error('gramRs primary not ready');
