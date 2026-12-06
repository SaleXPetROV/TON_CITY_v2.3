/** Falling snow over the whole screen (the New Year season page and «Бизнесы» while the New Year season is on).
 *  Two tiled layers of flakes slide down on the GPU (transform only); it never catches taps and stops with
 *  «reduce motion». */
const CSS = `.sn-snowfall{position:fixed;inset:0;z-index:90;pointer-events:none;overflow:hidden}
.sn-snowfall::before,.sn-snowfall::after{content:"";position:absolute;left:0;right:0;bottom:0;will-change:transform}
.sn-snowfall::before{top:-220px;opacity:.6;background-image:radial-gradient(1.5px 1.5px at 15px 25px,#fff 50%,transparent 51%),radial-gradient(1px 1px at 70px 90px,#fff 50%,transparent 51%),radial-gradient(1.5px 1.5px at 120px 40px,#fff 50%,transparent 51%),radial-gradient(1px 1px at 180px 130px,#fff 50%,transparent 51%),radial-gradient(1.2px 1.2px at 40px 160px,#fff 50%,transparent 51%),radial-gradient(1.5px 1.5px at 150px 200px,#fff 50%,transparent 51%),radial-gradient(1px 1px at 100px 120px,#fff 50%,transparent 51%),radial-gradient(1.2px 1.2px at 205px 60px,#fff 50%,transparent 51%),radial-gradient(1px 1px at 60px 215px,#fff 50%,transparent 51%);background-size:220px 220px;animation:snDrop1 14s linear infinite}
.sn-snowfall::after{top:-340px;opacity:.75;background-image:radial-gradient(3px 3px at 30px 60px,rgba(255,255,255,.95) 45%,transparent 100%),radial-gradient(2.5px 2.5px at 150px 20px,rgba(255,255,255,.95) 45%,transparent 100%),radial-gradient(3px 3px at 260px 140px,rgba(255,255,255,.95) 45%,transparent 100%),radial-gradient(2.5px 2.5px at 90px 250px,rgba(255,255,255,.95) 45%,transparent 100%),radial-gradient(3px 3px at 300px 300px,rgba(255,255,255,.95) 45%,transparent 100%),radial-gradient(2px 2px at 200px 220px,rgba(255,255,255,.95) 45%,transparent 100%),radial-gradient(2px 2px at 330px 40px,rgba(255,255,255,.95) 45%,transparent 100%);background-size:340px 340px;animation:snDrop2 21s linear infinite}
@keyframes snDrop1{from{transform:translate3d(0,0,0)}to{transform:translate3d(0,220px,0)}}
@keyframes snDrop2{from{transform:translate3d(0,0,0)}to{transform:translate3d(0,340px,0)}}
@media (prefers-reduced-motion: reduce){.sn-snowfall::before,.sn-snowfall::after{animation:none}}`;

export default function Snowfall({ testId = 'snowfall' }) {
  return (
    <>
      <div className="sn-snowfall" aria-hidden="true" data-testid={testId} />
      <style>{CSS}</style>
    </>
  );
}
