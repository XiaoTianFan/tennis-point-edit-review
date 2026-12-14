// One shared private history file. Concurrent tabs may read freely, but a
// result computed on an older snapshot must never overwrite newer changes.
const changed=()=>Error('A newer review is saved in this browser. Reload before editing.');
function perform(db,mode,work) {
  return new Promise((resolve,reject)=>{
    const tx=db.transaction('values',mode), table=tx.objectStore('values');
    let result,failure;
    tx.oncomplete=()=>resolve(result);
    tx.onabort=()=>reject(failure||tx.error||changed());
    work(table,value=>{result=value;},error=>{failure=error;tx.abort();});
  });
}
function connect(name){
  return new Promise((resolve,reject)=>{
    const request=indexedDB.open(name,1);
    request.onupgradeneeded=()=>request.result.createObjectStore('values');
    request.onsuccess=()=>resolve(request.result);
    request.onerror=()=>reject(request.error);
    request.onblocked=()=>reject(Error('Close other review tabs and reload.'));
  });
}

export async function storage(version) {
  const db=await connect('courtside-review-'+version);
  db.onversionchange=()=>db.close();
  const revision=table=>table.get('sequence');
  return {
    async read(id) {
      return perform(db,'readonly',(table,ok)=>{
        const a=table.get(id), b=table.get('library'), r=revision(table);
        r.onsuccess=()=>ok({state:a.result,db:b.result,rev:r.result||0});
      });
    },
    async write(id,expected,state,library) {
      return perform(db,'readwrite',(table,ok,fail)=>{
        const r=revision(table);
        r.onsuccess=()=>{
          const rev=r.result||0;
          if(rev!==expected){fail(changed());return;}
          if(library)table.put(library,'library');
          if(state)table.put(state,id);
          table.put(rev+1,'sequence');
          ok(rev+1);
        };
      });
    },
    async reset() {
      await perform(db,'readwrite',(table,ok)=>{
        const r=revision(table);
        r.onsuccess=()=>{
          table.clear();
          table.put((r.result||0)+1,'sequence');
          ok();
        };
      });
    }
  };
}
