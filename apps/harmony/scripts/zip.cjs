// Small ZIP32 reader/writer for this probe's build outputs. No third-party dependencies.
const zlib = require('node:zlib');
// Bounded ZIP32 tooling; the media payload adds two codecs and a CJK font.
const LIMIT = 256 * 1024 * 1024;
const table = Array.from({length:256},(_,n)=>{let c=n;for(let k=0;k<8;k++)c=(c&1)?0xedb88320^(c>>>1):c>>>1;return c>>>0;});
function crc32(data){let c=0xffffffff;for(const b of data)c=table[(c^b)&255]^(c>>>8);return(c^0xffffffff)>>>0;}
function nameCheck(name){if(!name||name.includes('\\')||name.startsWith('/')||name.includes(':')||name.includes('\0')||name.split('/').some(x=>x==='..'||x==='.')||Buffer.byteLength(name)>65535)throw new Error('Unsafe ZIP entry name');}
function readZip(data){
 if(data.length>LIMIT||data.length<22)throw new Error('ZIP size outside probe limits');
 let eocd=-1;for(let i=data.length-22;i>=Math.max(0,data.length-65557);i--){if(data.readUInt32LE(i)===0x06054b50&&i+22+data.readUInt16LE(i+20)===data.length){eocd=i;break;}}
 if(eocd<0)throw new Error('ZIP end record missing');
 const count=data.readUInt16LE(eocd+10),offset=data.readUInt32LE(eocd+16),centralSize=data.readUInt32LE(eocd+12);
 if(count===65535||offset===0xffffffff||data.readUInt16LE(eocd+4)||data.readUInt16LE(eocd+6)||data.readUInt16LE(eocd+8)!==count||offset+centralSize!==eocd)throw new Error('ZIP64 or multi-disk archive is not supported by this small probe');
 let cursor=offset;const entries=[],seen=new Set();
 for(let i=0;i<count;i++){
  if(cursor+46>eocd||data.readUInt32LE(cursor)!==0x02014b50)throw new Error('Invalid ZIP central header');
  const flags=data.readUInt16LE(cursor+8),method=data.readUInt16LE(cursor+10),crc=data.readUInt32LE(cursor+16),packed=data.readUInt32LE(cursor+20),size=data.readUInt32LE(cursor+24);
  const nl=data.readUInt16LE(cursor+28),xl=data.readUInt16LE(cursor+30),cl=data.readUInt16LE(cursor+32),local=data.readUInt32LE(cursor+42);
  if(cursor+46+nl+xl+cl>eocd||flags&1||![0,8].includes(method)||size>LIMIT||packed>LIMIT||local+30>offset)throw new Error('Unsupported or oversized ZIP entry');
  const name=data.subarray(cursor+46,cursor+46+nl).toString('utf8');nameCheck(name);if(seen.has(name))throw new Error('Duplicate ZIP entry');seen.add(name);
  if(data.readUInt32LE(local)!==0x04034b50)throw new Error('Invalid ZIP local header');
  const lnl=data.readUInt16LE(local+26),lxl=data.readUInt16LE(local+28),start=local+30+lnl+lxl;
  if(start+packed>offset||data.subarray(local+30,local+30+lnl).toString('utf8')!==name)throw new Error('ZIP local header mismatch');
  entries.push({name,method,crc,size,compressed:data.subarray(start,start+packed),attrs:data.readUInt32LE(cursor+38)});cursor+=46+nl+xl+cl;
 }
 if(cursor!==eocd)throw new Error('ZIP central size mismatch');return entries;
}
function bytes(entry){const data=entry.method===0?entry.compressed:zlib.inflateRawSync(entry.compressed,{maxOutputLength:LIMIT});if(data.length!==entry.size||crc32(data)!==entry.crc)throw new Error('ZIP length/CRC mismatch: '+entry.name);return data;}
function stored(name,data,attrs=0){nameCheck(name);return{name,method:0,crc:crc32(data),size:data.length,compressed:data,attrs};}
function writeZip(entries){
 if(entries.length>=65535)throw new Error('ZIP entry count too large');let offset=0;const parts=[],central=[],seen=new Set();
 for(const e of entries){nameCheck(e.name);if(seen.has(e.name))throw new Error('Duplicate ZIP entry');seen.add(e.name);const name=Buffer.from(e.name);const lh=Buffer.alloc(30);
  lh.writeUInt32LE(0x04034b50);lh.writeUInt16LE(20,4);lh.writeUInt16LE(0x800,6);lh.writeUInt16LE(e.method,8);lh.writeUInt16LE(33,12);lh.writeUInt32LE(e.crc,14);lh.writeUInt32LE(e.compressed.length,18);lh.writeUInt32LE(e.size,22);lh.writeUInt16LE(name.length,26);
  parts.push(lh,name,e.compressed);const ch=Buffer.alloc(46);ch.writeUInt32LE(0x02014b50);ch.writeUInt16LE(0x314,4);ch.writeUInt16LE(20,6);ch.writeUInt16LE(0x800,8);ch.writeUInt16LE(e.method,10);ch.writeUInt16LE(33,14);ch.writeUInt32LE(e.crc,16);ch.writeUInt32LE(e.compressed.length,20);ch.writeUInt32LE(e.size,24);ch.writeUInt16LE(name.length,28);ch.writeUInt32LE(e.attrs||0,38);ch.writeUInt32LE(offset,42);central.push(ch,name);offset+=lh.length+name.length+e.compressed.length;
 }
 const directory=Buffer.concat(central),end=Buffer.alloc(22);end.writeUInt32LE(0x06054b50);end.writeUInt16LE(entries.length,8);end.writeUInt16LE(entries.length,10);end.writeUInt32LE(directory.length,12);end.writeUInt32LE(offset,16);
 if(offset+directory.length+22>LIMIT)throw new Error('ZIP output too large');return Buffer.concat([...parts,directory,end]);
}
module.exports={readZip,bytes,stored,writeZip,crc32};
