'use strict';
// A new document is a hard context boundary: no old response can update a new mode/user.
const runMode=localStorage.getItem('yingji:mode')==='backend4'?'backend4':'demo';
document.body.dataset.mode=runMode;
const modeSelect=document.querySelector('#mode-select');
modeSelect.value=runMode;
modeSelect.onchange=()=>{localStorage.setItem('yingji:mode',modeSelect.value);location.reload();};
const modeScript=document.createElement('script');
modeScript.src=runMode==='backend4'?'/static/backend4-ui.js?v=unified-1':'/static/app.js?v=unified-1';
document.body.append(modeScript);
