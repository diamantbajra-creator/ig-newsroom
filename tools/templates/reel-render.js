const {chromium}=require('playwright');const fs=require('fs');const {spawn}=require('child_process');
(async()=>{const full=process.argv[2]==='full';const b=await chromium.launch();const p=await b.newPage({viewport:{width:1080,height:1920}});
await p.goto('file:///home/user/reel/reel.html');await p.evaluate('document.fonts.ready');
if(!full){for(const [i,t] of [[1,1.5],[2,4.8],[3,7.8],[4,10.6],[5,13.8],[6,17]]){await p.evaluate(`seek(${t})`);await p.screenshot({path:`still${i}.jpg`,type:'jpeg',quality:85});}}
else{const FPS=30,DUR=18;const ff=spawn('ffmpeg',['-y','-loglevel','error','-f','image2pipe','-framerate',''+FPS,'-c:v','mjpeg','-i','-','-i','a.wav','-c:v','libx264','-preset','medium','-crf','18','-pix_fmt','yuv420p','-c:a','aac','-b:a','160k','-shortest','-movflags','+faststart','reel.mp4']);
for(let i=0;i<FPS*DUR;i++){await p.evaluate(`seek(${i/FPS})`);const buf=await p.screenshot({type:'jpeg',quality:90});if(!ff.stdin.write(buf))await new Promise(r=>ff.stdin.once('drain',r));}
ff.stdin.end();await new Promise(r=>ff.on('close',r));}
await b.close();})();
