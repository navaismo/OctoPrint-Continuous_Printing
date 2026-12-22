$(function () {
    function ContinuousPrintingViewModel(parameters) {
        var self = this, settings = parameters[0], inspectionActive = false, previewId = 0, contextVersion = 0, timer = null, dragged = -1, suggestions = [];
        self.sources = ko.observableArray([]); self.available = ko.observableArray([]); self.browsing = ko.observable(false);
        self.outputName = ko.observable('continuous-print.gcode'); self.fabricWidth = ko.observable(''); self.axis = ko.observable('Y'); self.gap = ko.observable('1');
        self.seams = ko.observableArray([]); self.activeSeam = ko.observable(0); self.selection = ko.observable('exit');
        self.selectedSegment = ko.observable(0); self.zoom = ko.observable(1); self.panX = ko.observable(0); self.panY = ko.observable(0); self.dragging = false;
        self.view = ko.observable('assembly'); self.stage = ko.observable(1); self.context = ko.observable(null);
        self.scriptDrafts = ko.observable(null); self.scriptDraftsOpen = ko.observable(false); self.dryRun = ko.observable(false); self.busy = ko.observable(false); self.previewBusy = ko.observable(false);
        self.status = ko.observable(''); self.saved = ko.observable(''); self.image = ko.observable(''); self.layout = ko.observable(null); self.warnings = ko.observableArray([]);
        self.totalLayers = ko.pureComputed(function () { return self.sources().reduce(function (n, s) { return n + (s.meta() ? s.meta().layers : 0); }, 0); });
        self.pauseCount = ko.pureComputed(function () { return Math.max(0, self.sources().length * 2 - 1); });
        self.duration = ko.pureComputed(function () {
            var items = self.sources().map(function (s) { return s.meta(); });
            if (!items.length || items.some(function (x) { return !x || x.duration_seconds === null; })) return 'Unknown';
            var minutes = Math.round(items.reduce(function (n, x) { return n + x.duration_seconds; }, 0) / 60);
            return Math.floor(minutes / 60) + 'h ' + (minutes % 60) + 'm';
        });
        self.ready = ko.pureComputed(function () { var c = self.context(); return !!(c && c.volume.width && c.volume.depth && c.volume.height && c.volume.formFactor === 'rectangular' && c.volume.origin === 'lowerleft'); });
        self.blockers = ko.pureComputed(function () {
            var c=self.context(), out=[];
            if (!c) return ['Loading printer settings.'];
            if (!c.volume.width || !c.volume.depth || !c.volume.height) out.push('Set width, depth and height in the active printer profile.');
            if (c.volume.formFactor !== 'rectangular' || c.volume.origin !== 'lowerleft') out.push('Select a rectangular printer profile with a front-left origin.');
            if (self.sources().length < 2) out.push('Select at least two compatible segments.');
            if (self.sources().some(function(s){return s.state() !== 'ready';})) out.push('Resolve source analysis errors.');
            if (!/^[^/\\]+\.gcode$/i.test(self.outputName()) || self.outputName().charAt(0) === '.') out.push('Enter a simple .gcode output filename.');
            return out;
        });
        self.printerStatus = ko.pureComputed(function () { var c = self.context(); if (!c) return 'Loading printer profile…'; var notes=[]; if (!c.limits_verified || !c.limits_configured) notes.push('Profile-based travel bounds are provisional and are not verified software endstops'); if (!c.parking_configured) notes.push('Using provisional parking at X0 and the rear plate edge'); if (!c.scripts_reviewed) notes.push('Pause scripts are not reviewed'); c.scripts.forEach(function(s){if(s.status !== 'present') notes.push(s.name+' is '+s.status);}); notes.push('Fabric and clearance are not physically verified'); return notes.join(' · ')+'.'; });
        self.scriptStatus = ko.pureComputed(function () { var c = self.context(); if (!c) return ''; return 'Pause scripts: ' + c.scripts.map(function (s) { return s.name + ' ' + s.status + (s.contains_extrusion ? ' (extrusion)' : ' (no extrusion detected)') + (s.status === 'present' && !s.motion_detected ? ' (no XYZ motion detected)' : ''); }).join(' · ') + '. Inspection does not establish safety.'; });
        self.currentSeam = ko.pureComputed(function () { return self.seams()[self.activeSeam()] || null; });
        self.stageOptions = ko.pureComputed(function () { return self.sources().map(function (_, i) { return i + 1; }); });
        self.seamSummary = ko.pureComputed(function () { var s=self.currentSeam(); if(!s || !s.valid()) return 'Select two segment edges to define the seam.'; return 'Manual fabric translation: X '+Number(s.dx()).toFixed(2)+' mm, Y '+Number(s.dy()).toFixed(2)+' mm. Original print trajectories remain unchanged; align corresponding mark endpoints.'; });
        self.canGenerate = ko.pureComputed(function () { return self.ready() && self.sources().length >= 2 && self.sources().every(function(s) { return s.state() === 'ready'; }) && self.blockers().length === 0 && !self.busy(); });
        function item(path) { var source = {path: path, name: path.split('/').pop(), meta: ko.observable(null), state: ko.observable('analyzing'), error: ko.observable(null), x: ko.observable(0), y: ko.observable(0), rotation: ko.observable(0)}; [source.x, source.y, source.rotation].forEach(function(v){ v.subscribe(draw); }); return source; }
        self.selected = ko.pureComputed(function(){return self.sources()[Number(self.selectedSegment())] || null;});
        self.resetPlacement = function(){var s=self.selected(); if(s){s.x(0);s.y(0);s.rotation(0);}};
        function requestError(xhr) { return (xhr.responseJSON || {}).error || 'The request failed. Check the plugin log.'; }
        function refreshContext() { contextVersion++; OctoPrint.get('plugin/continuous_printing/context').done(function (c) { self.context(c); draw(); schedulePreview(); }).fail(function (x) { self.status(requestError(x)); }); }
        self.openSettings = function () {
            var dialog=$('#settings_dialog'), body=dialog.find('.modal-body').first(), content=$('#settings_dialog_content');
            var oldBody=body[0] && body[0].style.minHeight, oldContent=content[0] && content[0].style.minHeight;
            var height=Math.max(250, Math.min(600, Math.floor(window.innerHeight * .65)));
            dialog.one('hidden', function(){if(body[0])body[0].style.minHeight=oldBody || '';if(content[0])content[0].style.minHeight=oldContent || '';});
            settings.show('#settings_plugin_continuous_printing');
            body.css('min-height', height+'px'); content.css('min-height', (height-30)+'px');
            dialog.css('margin-top', -(dialog.outerHeight()/2)+'px');
        };
        self.showScriptDrafts = function () { self.scriptDraftsOpen(!self.scriptDraftsOpen()); if (self.scriptDraftsOpen() && !self.scriptDrafts()) OctoPrint.get('plugin/continuous_printing/script-drafts').done(function(data){self.scriptDrafts(data);}).fail(function(x){self.status(requestError(x));}); };
        self.browse = function () { self.browsing(!self.browsing()); if (!self.browsing()) return; OctoPrint.files.listForLocation('local', true).done(function (data) { var list = []; function walk(items) { (items || []).forEach(function (x) { if (x.type === 'folder') walk(x.children); else if (/\.(gcode|gco|g)$/i.test(x.path)) list.push(x); }); } walk(data.files); self.available(list); }).fail(function (x) { self.status(requestError(x)); }); };
        self.add = function (file) { self.sources.push(item(file.path)); self.browsing(false); };
        self.remove = function (file) { self.sources.remove(file); };
        self.move = function (index, delta) { var list = self.sources().slice(), target = index + delta; if (target < 0 || target >= list.length) return; list.splice(target, 0, list.splice(index, 1)[0]); self.sources(list); };
        self.startDrag = function (index, event) { dragged = index; event.dataTransfer.effectAllowed = 'move'; event.dataTransfer.setData('text/plain', String(index)); return true; };
        self.dragOver = function (_, event) { event.preventDefault(); return false; };
        self.reorder = function (target, event) { event.preventDefault(); event.stopPropagation(); if (dragged >= 0) self.move(dragged, target - dragged); dragged = -1; return false; };
        function uploadFiles(files) { self.status('Uploading…'); var chain = Promise.resolve(); Array.from(files).forEach(function (file) { chain = chain.then(function () { return OctoPrint.files.upload('local', file); }).then(function (result) { var response = Array.isArray(result) ? result[0] : result, local = response.file || (response.files && response.files.local); if (!local || !local.path) throw new Error('Upload response did not contain a stored file.'); self.sources.push(item(local.path)); }); }); chain.then(function () { self.status(''); }, function (error) { self.status(error.message || 'Upload failed.'); }); }
        self.upload = function (_, event) { uploadFiles(event.target.files || []); event.target.value = ''; };
        self.dropFiles = function (_, event) { event.preventDefault(); event.stopPropagation(); uploadFiles(event.dataTransfer.files || []); return false; };
        self.segmentDetails = function (s) { var m = s.meta(); if (!m) return s.state() === 'failed' ? 'Analysis failed' : 'Analyzing…'; var b = m.bounds, size = b ? (b[0][1]-b[0][0]).toFixed(1) + ' × ' + (b[1][1]-b[1][0]).toFixed(1) + ' × ' + (m.object_height_mm === null ? '?' : m.object_height_mm.toFixed(1)) + ' mm' : 'Dimensions unknown'; return [m.material || 'Material unknown', m.duration_text || 'Time unknown', m.layers + ' layers', size].join(' · '); };
        function seam(suggestion) {
            var a=suggestion && suggestion.exit_xy || ['', ''], b=suggestion && suggestion.entry_xy || ['', ''];
            var s={exitX:ko.observable(a[0]),exitY:ko.observable(a[1]),entryX:ko.observable(b[0]),entryY:ko.observable(b[1]),direction:ko.observable('auto'),dx:ko.observable(0),dy:ko.observable(0)};
            s.valid=ko.pureComputed(function(){return [s.exitX(),s.exitY(),s.entryX(),s.entryY(),s.dx(),s.dy()].every(function(v){return v!=='' && Number.isFinite(Number(v));});});
            [s.exitX,s.exitY,s.entryX,s.entryY,s.direction,s.dx,s.dy].forEach(function(v){v.subscribe(function(){draw();if(!self.dragging)schedulePreview();});});
            if(s.valid()) align(s); return s;
        }
        function align(s) { if(!s || !s.valid())return; var axis=self.axis()==='X'?0:1, a=[Number(s.exitX()),Number(s.exitY())],b=[Number(s.entryX()),Number(s.entryY())], d=[b[0]-a[0],b[1]-a[1]], direction=s.direction()==='auto'?(a[axis]>=b[axis]?-1:1):Number(s.direction()); d[axis]+=direction*(Number(self.gap())||0);s.dx(d[0]);s.dy(d[1]); }
        self.alignEdges=function(){align(self.currentSeam());};
        function inspect() {
            self.saved('');
            if (inspectionActive) return;
            var source = self.sources().find(function(item) { return item.state() === 'analyzing'; });
            if (!source) { draw(); return; }
            inspectionActive = true;
            OctoPrint.postJson('plugin/continuous_printing/inspect', {sources: [source.path], axis: self.axis(), manual_alignment: true}).done(function(data) {
                if (self.sources().indexOf(source) < 0) return;
                var m = data.sources[0];
                source.meta(m.analysis_status === 'failed' ? null : m);
                source.error(m.error || null);
                source.state(m.analysis_status || 'ready');
                draw();
            }).fail(function(x) {
                if (self.sources().indexOf(source) >= 0) {
                    source.meta(null); source.state('failed'); source.error({message: requestError(x)}); draw();
                }
            }).always(function() { inspectionActive = false; inspect(); });
        }
        self.retry = function(source) { source.error(null); source.state('analyzing'); inspect(); };
        function jobConfig() { return {manual_alignment: true}; }
        function schedulePreview() { draw(); }
        self.suggest = function () { var i=self.activeSeam(), s=self.currentSeam(), proposed=suggestions[i]; if(!s || !proposed)return; s.exitX(proposed.exit_xy[0]); s.exitY(proposed.exit_xy[1]); s.entryX(proposed.entry_xy[0]); s.entryY(proposed.entry_xy[1]); s.direction('auto'); align(s); };
        self.generate = function (dryOnly) {
            dryOnly = dryOnly === true;
            if (!self.canGenerate()) return;
            var config; try { config=jobConfig(); } catch(error) { self.status(error.message); return; }
            var snapshot=JSON.stringify({sources:self.sources().map(function(s){return s.path;}), configuration:config, dry_run:(dryOnly || self.dryRun()), context:contextVersion});
            self.busy(true); self.saved(''); self.status('Generating…');
            OctoPrint.postJson('plugin/continuous_printing/prepare', {sources:self.sources().map(function(s){return s.path;}), configuration:config, simple:true, dry_run:(dryOnly || self.dryRun())}).done(function(data){
                try { if(snapshot !== JSON.stringify({sources:self.sources().map(function(s){return s.path;}), configuration:jobConfig(), dry_run:(dryOnly || self.dryRun()), context:contextVersion})) { self.status('The job changed during generation. Review it and generate again.'); self.busy(false); return; } }
                catch(error) { self.status('The job changed during generation. Review it and generate again.'); self.busy(false); return; }
                self.warnings((data.report.unresolved || []).concat(data.report.firmware_diagnostics || []));
                var name=self.outputName().trim();
                OctoPrint.postJson('plugin/continuous_printing/save', {token:data.token, name:name, confirmed:true, dry_run_only:dryOnly}).done(function(saved){self.saved('Saved '+(saved.saved || saved.dry_run)+(saved.saved && saved.dry_run ? ' and '+saved.dry_run : '')+'. No print started.');self.status('');}).fail(function(x){self.status(requestError(x));}).always(function(){self.busy(false);});
            }).fail(function(x){self.status(requestError(x));self.busy(false);});
        };
        function dimensions() { var c=self.context(), v=c && c.volume; return v && v.width && v.depth ? [v.width,v.depth] : null; }
        function nearest(paths, x, y) { var best=null, distance=Infinity; paths.forEach(function(p){var dx=p[2]-p[0],dy=p[3]-p[1], len=dx*dx+dy*dy, t=len ? Math.max(0,Math.min(1,((x-p[0])*dx+(y-p[1])*dy)/len)) : 0, px=p[0]+t*dx, py=p[1]+t*dy, d=(px-x)*(px-x)+(py-y)*(py-y);if(d<distance){distance=d;best=[px,py];}});return best; }
        function intersections(paths, axis, cross) { var along=axis==='X'?0:1, across=1-along, out=[];paths.forEach(function(p){var a=[p[0],p[1]],b=[p[2],p[3]],lo=Math.min(a[across],b[across]),hi=Math.max(a[across],b[across]);if(cross<lo-1e-7||cross>hi+1e-7)return;var d=b[across]-a[across];if(Math.abs(d)<1e-9){if(Math.abs(cross-a[across])<1e-7)out.push(a[along],b[along]);}else out.push(a[along]+(cross-a[across])/d*(b[along]-a[along]));});return out; }
        self.canvasClick = function (_, event) {
            if (self.view() !== 'seam') return; var i=self.activeSeam(), a=self.sources()[i], b=self.sources()[i+1], s=self.currentSeam(), dims=dimensions(); if(!a||!b||!a.meta()||!b.meta()||!s||!dims)return;
            var canvas=event.currentTarget; if (canvas.dataset.ocpSelect) self.selection(canvas.dataset.ocpSelect); var rect=canvas.getBoundingClientRect(), px=(event.clientX-rect.left)*canvas.width/rect.width, py=(event.clientY-rect.top)*canvas.height/rect.height, scale=Math.min((canvas.width-70)/dims[0],(canvas.height-70)/dims[1]), ox=(canvas.width-dims[0]*scale)/2, oy=(canvas.height-dims[1]*scale)/2;
            var point=nearest((self.selection()==='exit'?a:b).meta().paths,(px-ox)/scale,dims[1]-(py-oy)/scale); if(!point)return;
            function round(n){return Math.round(n*10000)/10000;} point=point.map(round);
            if(self.selection()==='exit'){s.exitX(point[0]);s.exitY(point[1]);} else {s.entryX(point[0]);s.entryY(point[1]);}
            self.status('');
        };
        function draw() {
            var dims=dimensions(), canvas=document.getElementById('ocp-geometry'); if(!dims || !canvas)return;
            var ctx=canvas.getContext('2d'), scale=Math.min((canvas.width-70)/dims[0],(canvas.height-70)/dims[1])*self.zoom();
            var ox=(canvas.width-dims[0]*scale)/2+self.panX(), oy=(canvas.height-dims[1]*scale)/2+self.panY();
            ctx.clearRect(0,0,canvas.width,canvas.height); ctx.fillStyle='#fff'; ctx.fillRect(ox,oy,dims[0]*scale,dims[1]*scale); ctx.strokeStyle='#65717e';ctx.strokeRect(ox,oy,dims[0]*scale,dims[1]*scale);
            var colors=['#1686c7','#e35a38','#159c80','#a25bae','#d39920'];
            self.sources().forEach(function(src,i){var m=src.meta();if(!m || !m.bounds)return; var cx=(m.bounds[0][0]+m.bounds[0][1])/2,cy=(m.bounds[1][0]+m.bounds[1][1])/2;
                ctx.save();ctx.translate(ox+(cx+Number(src.x()))*scale,oy+(dims[1]-cy-Number(src.y()))*scale);ctx.rotate(-Number(src.rotation())*Math.PI/180);ctx.beginPath();ctx.strokeStyle=colors[i%colors.length];ctx.lineWidth=Number(self.selectedSegment())===i?3:1.5;
                m.paths.forEach(function(p){ctx.moveTo((p[0]-cx)*scale,-(p[1]-cy)*scale);ctx.lineTo((p[2]-cx)*scale,-(p[3]-cy)*scale);});ctx.stroke();ctx.restore();});
        }
        var pointer=null;
        self.editorDown=function(_,event){if(event.button!==0)return true;var canvas=event.currentTarget,rect=canvas.getBoundingClientRect(),dims=dimensions();if(!dims)return true;
            var scale=Math.min((canvas.width-70)/dims[0],(canvas.height-70)/dims[1])*self.zoom(), ox=(canvas.width-dims[0]*scale)/2+self.panX(),oy=(canvas.height-dims[1]*scale)/2+self.panY();
            var mx=((event.clientX-rect.left)*canvas.width/rect.width-ox)/scale,my=dims[1]-((event.clientY-rect.top)*canvas.height/rect.height-oy)/scale,best=Infinity,chosen=-1;
            self.sources().forEach(function(src,i){var m=src.meta();if(!m||!m.bounds)return;var cx=(m.bounds[0][0]+m.bounds[0][1])/2,cy=(m.bounds[1][0]+m.bounds[1][1])/2,angle=-Number(src.rotation())*Math.PI/180,dx=mx-cx-Number(src.x()),dy=my-cy-Number(src.y()),x=cx+dx*Math.cos(angle)-dy*Math.sin(angle),y=cy+dx*Math.sin(angle)+dy*Math.cos(angle),p=nearest(m.paths,x,y);if(p){var d=Math.hypot(p[0]-x,p[1]-y);if(d<best){best=d;chosen=i;}}});
            var pan=event.shiftKey||chosen<0||best>10/scale;if(!pan)self.selectedSegment(chosen);pointer={x:event.clientX,y:event.clientY,scale:scale,rx:canvas.width/rect.width,ry:canvas.height/rect.height,pan:pan,index:chosen};event.preventDefault();return false;};
        self.editorMove=function(_,event){if(!pointer)return true;var dx=(event.clientX-pointer.x)*pointer.rx,dy=(event.clientY-pointer.y)*pointer.ry;pointer.x=event.clientX;pointer.y=event.clientY;if(pointer.pan){self.panX(self.panX()+dx);self.panY(self.panY()+dy);}else{var s=self.sources()[pointer.index];s.x(Number(s.x())+dx/pointer.scale);s.y(Number(s.y())-dy/pointer.scale);}event.preventDefault();return false;};
        self.editorUp=function(){pointer=null;return true;};
        self.changeZoom=function(factor){self.zoom(Math.max(.1,Math.min(5,self.zoom()*factor)));};
        self.resetView=function(){self.zoom(1);self.panX(0);self.panY(0);};
        self.sources.subscribe(inspect); self.fabricWidth.subscribe(function(){draw();schedulePreview();}); self.gap.subscribe(function(){self.seams().forEach(align);draw();schedulePreview();}); [self.activeSeam,self.view,self.stage,self.layout,self.selectedSegment,self.zoom,self.panX,self.panY].forEach(function(v){v.subscribe(draw);});
        self.onBeforeBinding = refreshContext; self.onEventSettingsUpdated = refreshContext;
        self.onEventPrinterProfileModified = refreshContext; self.onEventConnected = refreshContext;
        self.onAfterBinding = function () { draw(); };
    }
    OCTOPRINT_VIEWMODELS.push({construct: ContinuousPrintingViewModel, dependencies: ['settingsViewModel'], elements: ['#tab_plugin_continuous_printing']});
});
