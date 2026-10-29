'use strict';
(function(root){
  class HistoryWindow {
    constructor({step=20,max=200}={}){this.step=step;this.max=max;this.reset();}
    reset(){this.limit=this.step;this.rows=[];this.exhausted=false;}
    accept(rows){this.rows=rows;this.exhausted=!rows.length||Math.min(...rows.map(m=>m.turn_id))<=1;return rows;}
    get canLoadMore(){return !this.exhausted&&this.limit<this.max;}
    more(){this.limit=Math.min(this.max,this.limit+this.step);return this.limit;}
  }
  const api={HistoryWindow};
  if(typeof module!=='undefined')module.exports=api;else root.MovieHistory=api;
})(globalThis);
