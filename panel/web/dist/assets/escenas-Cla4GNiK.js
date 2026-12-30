import{A as e,C as i,D,E,M as t,N as a,O as o,S as s,T as c,_,a as v,b,c as f,d,escapar as m,etiqueta as h,f as g,g as S,h as n,i as M,j,k,l,m as C,n as w,o as T,p,r,s as O,u,v as ee,w as A,x,y}from"./escena3d-C1hZ1vHo.js";import{i as te,n as N,r as ne,t as re}from"./index-CKyNNGLM.js";var ie=new M,P=new j,F=class extends g{constructor(){super(),this.isLineSegmentsGeometry=!0,this.type=`LineSegmentsGeometry`,this.setIndex([0,2,1,2,3,1,2,4,3,4,5,3,4,6,5,6,7,5]),this.setAttribute(`position`,new u([-1,2,0,1,2,0,-1,1,0,1,1,0,-1,0,0,1,0,0,-1,-1,0,1,-1,0],3)),this.setAttribute(`uv`,new u([-1,2,1,2,-1,1,1,1,-1,-1,1,-1,-1,-2,1,-2],2))}applyMatrix4(e){let t=this.attributes.instanceStart,n=this.attributes.instanceEnd;return t!==void 0&&(t.applyMatrix4(e),n.applyMatrix4(e),t.needsUpdate=!0),this.boundingBox!==null&&this.computeBoundingBox(),this.boundingSphere!==null&&this.computeBoundingSphere(),this}setPositions(e){let t;e instanceof Float32Array?t=e:Array.isArray(e)&&(t=new Float32Array(e));let n=this.attributes.instanceStart;if(n!==void 0&&n.count===t.length/6)n.data.array=t,n.data.needsUpdate=!0;else{let e=new p(t,6,1);this.setAttribute(`instanceStart`,new C(e,3,0)),this.setAttribute(`instanceEnd`,new C(e,3,3))}return this.instanceCount=this.attributes.instanceStart.count,this.computeBoundingBox(),this.computeBoundingSphere(),this}setColors(e){let t;e instanceof Float32Array?t=e:Array.isArray(e)&&(t=new Float32Array(e));let n=this.attributes.instanceColorStart;if(n!==void 0&&n.count===t.length/6)n.data.array=t,n.data.needsUpdate=!0;else{let e=new p(t,6,1);this.setAttribute(`instanceColorStart`,new C(e,3,0)),this.setAttribute(`instanceColorEnd`,new C(e,3,3))}return this}fromWireframeGeometry(e){return this.setPositions(e.attributes.position.array),this}fromEdgesGeometry(e){return this.setPositions(e.attributes.position.array),this}fromMesh(e){return this.fromWireframeGeometry(new a(e.geometry)),this}fromLineSegments(e){let t=e.geometry;return this.setPositions(t.attributes.position.array),this}computeBoundingBox(){this.boundingBox===null&&(this.boundingBox=new M);let e=this.attributes.instanceStart,t=this.attributes.instanceEnd;e!==void 0&&t!==void 0&&(this.boundingBox.setFromBufferAttribute(e),ie.setFromBufferAttribute(t),this.boundingBox.union(ie))}computeBoundingSphere(){this.boundingSphere===null&&(this.boundingSphere=new E),this.boundingBox===null&&this.computeBoundingBox();let e=this.attributes.instanceStart,t=this.attributes.instanceEnd;if(e!==void 0&&t!==void 0){let n=this.boundingSphere.center;this.boundingBox.getCenter(n);let r=0;for(let i=0,a=e.count;i<a;i++)P.fromBufferAttribute(e,i),r=Math.max(r,n.distanceToSquared(P)),P.fromBufferAttribute(t,i),r=Math.max(r,n.distanceToSquared(P));this.boundingSphere.radius=Math.sqrt(r),isNaN(this.boundingSphere.radius)&&console.error(`THREE.LineSegmentsGeometry.computeBoundingSphere(): Computed radius is NaN. The instanced position data is likely to have NaN values.`,this)}}toJSON(){}};r.line={worldUnits:{value:1},linewidth:{value:1},resolution:{value:new e},dashOffset:{value:0},dashScale:{value:1},dashSize:{value:1},gapSize:{value:1}},w.line={uniforms:k.merge([r.common,r.fog,r.line]),vertexShader:`
		#include <common>
		#include <color_pars_vertex>
		#include <fog_pars_vertex>
		#include <logdepthbuf_pars_vertex>
		#include <clipping_planes_pars_vertex>

		uniform float linewidth;
		uniform vec2 resolution;

		attribute vec3 instanceStart;
		attribute vec3 instanceEnd;

		attribute vec3 instanceColorStart;
		attribute vec3 instanceColorEnd;

		#ifdef WORLD_UNITS

			varying vec4 worldPos;
			varying vec3 worldStart;
			varying vec3 worldEnd;

			#ifdef USE_DASH

				varying vec2 vUv;

			#endif

		#else

			varying vec2 vUv;

		#endif

		#ifdef USE_DASH

			uniform float dashScale;
			attribute float instanceDistanceStart;
			attribute float instanceDistanceEnd;
			varying float vLineDistance;

		#endif

		float trimSegmentAlpha( const in vec4 start, const in vec4 end ) {

			// compute the interpolation factor needed to trim the segment so it terminates
			// between the camera plane and the near plane

			// conservative estimate of the near plane
			float a = projectionMatrix[ 2 ][ 2 ]; // 3nd entry in 3th column
			float b = projectionMatrix[ 3 ][ 2 ]; // 3nd entry in 4th column

			// we need different nearEstimate formula for reversed and default depth buffer
			// a is positive with a reversed depth buffer so it can be used for controlling the code flow
			float nearEstimate = ( a > 0.0 ) ? ( - b / ( a + 1.0 ) ) : ( - 0.5 * b / a );

			return ( nearEstimate - start.z ) / ( end.z - start.z );

		}

		void main() {

			#ifdef USE_COLOR

				vColor.xyz = ( position.y < 0.5 ) ? instanceColorStart : instanceColorEnd;

			#endif

			float aspect = resolution.x / resolution.y;

			// camera space
			vec4 start = modelViewMatrix * vec4( instanceStart, 1.0 );
			vec4 end = modelViewMatrix * vec4( instanceEnd, 1.0 );

			#ifdef USE_DASH

				float lineDistanceStart = dashScale * instanceDistanceStart;
				float lineDistanceEnd = dashScale * instanceDistanceEnd;

			#endif

			#ifdef WORLD_UNITS

				worldStart = start.xyz;
				worldEnd = end.xyz;

			#else

				vUv = uv;

			#endif

			// special case for perspective projection, and segments that terminate either in, or behind, the camera plane
			// clearly the gpu firmware has a way of addressing this issue when projecting into ndc space
			// but we need to perform ndc-space calculations in the shader, so we must address this issue directly
			// perhaps there is a more elegant solution -- WestLangley

			bool perspective = ( projectionMatrix[ 2 ][ 3 ] == - 1.0 ); // 4th entry in the 3rd column

			if ( perspective ) {

				if ( start.z < 0.0 && end.z >= 0.0 ) {

					float alpha = trimSegmentAlpha( start, end );
					end.xyz = mix( start.xyz, end.xyz, alpha );

					#ifdef USE_DASH

						lineDistanceEnd = mix( lineDistanceStart, lineDistanceEnd, alpha );

					#endif

				} else if ( end.z < 0.0 && start.z >= 0.0 ) {

					float alpha = trimSegmentAlpha( end, start );
					start.xyz = mix( end.xyz, start.xyz, alpha );

					#ifdef USE_DASH

						lineDistanceStart = mix( lineDistanceEnd, lineDistanceStart, alpha );

					#endif

				}

			}

			#ifdef USE_DASH

				vLineDistance = ( position.y < 0.5 ) ? lineDistanceStart : lineDistanceEnd;
				vUv = uv;

			#endif

			// clip space
			vec4 clipStart = projectionMatrix * start;
			vec4 clipEnd = projectionMatrix * end;

			// ndc space
			vec3 ndcStart = clipStart.xyz / clipStart.w;
			vec3 ndcEnd = clipEnd.xyz / clipEnd.w;

			// direction
			vec2 dir = ndcEnd.xy - ndcStart.xy;

			// account for clip-space aspect ratio
			dir.x *= aspect;
			dir = normalize( dir );

			#ifdef WORLD_UNITS

				vec3 worldDir = normalize( end.xyz - start.xyz );
				vec3 tmpFwd = perspective ? normalize( mix( start.xyz, end.xyz, 0.5 ) ) : vec3( 0.0, 0.0, - 1.0 );
				vec3 worldUp = normalize( cross( worldDir, tmpFwd ) );
				vec3 worldFwd = cross( worldDir, worldUp );
				worldPos = position.y < 0.5 ? start: end;

				// height offset
				float hw = linewidth * 0.5;
				worldPos.xyz += position.x < 0.0 ? hw * worldUp : - hw * worldUp;

				// don't extend the line if we're rendering dashes because we
				// won't be rendering the endcaps
				#ifndef USE_DASH

					// cap extension
					worldPos.xyz += position.y < 0.5 ? - hw * worldDir : hw * worldDir;

					// add width to the box
					worldPos.xyz += worldFwd * hw;

					// endcaps
					if ( position.y > 1.0 || position.y < 0.0 ) {

						worldPos.xyz -= worldFwd * 2.0 * hw;

					}

				#endif

				// project the worldpos
				vec4 clip = projectionMatrix * worldPos;

				// shift the depth of the projected points so the line
				// segments overlap neatly
				vec3 clipPose = ( position.y < 0.5 ) ? ndcStart : ndcEnd;

				// only shift the depth of vertices in front of the camera (#35137)
				if ( clip.w > 0.0 ) clip.z = clipPose.z * clip.w;

			#else

				vec2 offset = vec2( dir.y, - dir.x );
				// undo aspect ratio adjustment
				dir.x /= aspect;
				offset.x /= aspect;

				// sign flip
				if ( position.x < 0.0 ) offset *= - 1.0;

				// endcaps
				if ( position.y < 0.0 ) {

					offset += - dir;

				} else if ( position.y > 1.0 ) {

					offset += dir;

				}

				// adjust for linewidth
				offset *= linewidth;

				// adjust for clip-space to screen-space conversion // maybe resolution should be based on viewport ...
				offset /= resolution.y;

				// select end
				vec4 clip = ( position.y < 0.5 ) ? clipStart : clipEnd;

				// back to clip space
				offset *= clip.w;

				clip.xy += offset;

			#endif

			gl_Position = clip;

			vec4 mvPosition = ( position.y < 0.5 ) ? start : end; // this is an approximation

			#include <logdepthbuf_vertex>
			#include <clipping_planes_vertex>
			#include <fog_vertex>

		}
		`,fragmentShader:`
		uniform vec3 diffuse;
		uniform float opacity;
		uniform float linewidth;

		#ifdef USE_DASH

			uniform float dashOffset;
			uniform float dashSize;
			uniform float gapSize;

		#endif

		varying float vLineDistance;

		#ifdef WORLD_UNITS

			varying vec4 worldPos;
			varying vec3 worldStart;
			varying vec3 worldEnd;

			#ifdef USE_DASH

				varying vec2 vUv;

			#endif

		#else

			varying vec2 vUv;

		#endif

		#include <common>
		#include <color_pars_fragment>
		#include <fog_pars_fragment>
		#include <logdepthbuf_pars_fragment>
		#include <clipping_planes_pars_fragment>

		vec2 closestLineToLine(vec3 p1, vec3 p2, vec3 p3, vec3 p4) {

			float mua;
			float mub;

			vec3 p13 = p1 - p3;
			vec3 p43 = p4 - p3;

			vec3 p21 = p2 - p1;

			float d1343 = dot( p13, p43 );
			float d4321 = dot( p43, p21 );
			float d1321 = dot( p13, p21 );
			float d4343 = dot( p43, p43 );
			float d2121 = dot( p21, p21 );

			float denom = d2121 * d4343 - d4321 * d4321;

			float numer = d1343 * d4321 - d1321 * d4343;

			mua = numer / denom;
			mua = clamp( mua, 0.0, 1.0 );
			mub = ( d1343 + d4321 * ( mua ) ) / d4343;
			mub = clamp( mub, 0.0, 1.0 );

			return vec2( mua, mub );

		}

		void main() {

			float alpha = opacity;
			vec4 diffuseColor = vec4( diffuse, alpha );

			#include <clipping_planes_fragment>

			#ifdef USE_DASH

				if ( vUv.y < - 1.0 || vUv.y > 1.0 ) discard; // discard endcaps

				if ( mod( vLineDistance + dashOffset, dashSize + gapSize ) > dashSize ) discard; // todo - FIX

			#endif

			#ifdef WORLD_UNITS

				float len;

				if ( isOrthographic ) {

					// View rays are parallel to the z axis so the distance reduces to camera-space XY
					vec2 lineDir = worldEnd.xy - worldStart.xy;
					float t = clamp( dot( worldPos.xy - worldStart.xy, lineDir ) / dot( lineDir, lineDir ), 0.0, 1.0 );
					len = length( worldStart.xy + lineDir * t - worldPos.xy );

				} else {

					// Find the closest points on the view ray and the line segment
					vec3 rayEnd = normalize( worldPos.xyz ) * 1e5;
					vec3 lineDir = worldEnd - worldStart;
					vec2 params = closestLineToLine( worldStart, worldEnd, vec3( 0.0, 0.0, 0.0 ), rayEnd );

					vec3 p1 = worldStart + lineDir * params.x;
					vec3 p2 = rayEnd * params.y;
					vec3 delta = p1 - p2;
					len = length( delta );

				}

				float norm = len / linewidth;

				#ifndef USE_DASH

					#ifdef USE_ALPHA_TO_COVERAGE

						float dnorm = fwidth( norm );
						alpha = 1.0 - smoothstep( 0.5 - dnorm, 0.5 + dnorm, norm );

					#else

						if ( norm > 0.5 ) {

							discard;

						}

					#endif

				#endif

			#else

				#ifdef USE_ALPHA_TO_COVERAGE

					// artifacts appear on some hardware if a derivative is taken within a conditional
					float a = vUv.x;
					float b = ( vUv.y > 0.0 ) ? vUv.y - 1.0 : vUv.y + 1.0;
					float len2 = a * a + b * b;
					float dlen = fwidth( len2 );

					if ( abs( vUv.y ) > 1.0 ) {

						alpha = 1.0 - smoothstep( 1.0 - dlen, 1.0 + dlen, len2 );

					}

				#else

					if ( abs( vUv.y ) > 1.0 ) {

						float a = vUv.x;
						float b = ( vUv.y > 0.0 ) ? vUv.y - 1.0 : vUv.y + 1.0;
						float len2 = a * a + b * b;

						if ( len2 > 1.0 ) discard;

					}

				#endif

			#endif

			#include <logdepthbuf_fragment>
			#include <color_fragment>

			gl_FragColor = vec4( diffuseColor.rgb, alpha );

			#include <tonemapping_fragment>
			#include <colorspace_fragment>
			#include <fog_fragment>
			#include <premultiplied_alpha_fragment>

		}
		`};var I=class extends c{constructor(e){super({type:`LineMaterial`,uniforms:k.clone(w.line.uniforms),vertexShader:w.line.vertexShader,fragmentShader:w.line.fragmentShader,clipping:!0}),this.isLineMaterial=!0,this.setValues(e)}get color(){return this.uniforms.diffuse.value}set color(e){this.uniforms.diffuse.value=e}get worldUnits(){return`WORLD_UNITS`in this.defines}set worldUnits(e){e===!0!==this.worldUnits&&(this.needsUpdate=!0),e===!0?this.defines.WORLD_UNITS=``:delete this.defines.WORLD_UNITS}get linewidth(){return this.uniforms.linewidth.value}set linewidth(e){this.uniforms.linewidth&&(this.uniforms.linewidth.value=e)}get dashed(){return`USE_DASH`in this.defines}set dashed(e){e===!0!==this.dashed&&(this.needsUpdate=!0),e===!0?this.defines.USE_DASH=``:delete this.defines.USE_DASH}get dashScale(){return this.uniforms.dashScale.value}set dashScale(e){this.uniforms.dashScale.value=e}get dashSize(){return this.uniforms.dashSize.value}set dashSize(e){this.uniforms.dashSize.value=e}get dashOffset(){return this.uniforms.dashOffset.value}set dashOffset(e){this.uniforms.dashOffset.value=e}get gapSize(){return this.uniforms.gapSize.value}set gapSize(e){this.uniforms.gapSize.value=e}get opacity(){return this.uniforms.opacity.value}set opacity(e){this.uniforms&&(this.uniforms.opacity.value=e)}get resolution(){return this.uniforms.resolution.value}set resolution(e){this.uniforms.resolution.value.copy(e)}get alphaToCoverage(){return`USE_ALPHA_TO_COVERAGE`in this.defines}set alphaToCoverage(e){this.defines&&(e===!0!==this.alphaToCoverage&&(this.needsUpdate=!0),e===!0?this.defines.USE_ALPHA_TO_COVERAGE=``:delete this.defines.USE_ALPHA_TO_COVERAGE)}},L=new t,R=new j,z=new j,B=new t,V=new t,H=new t,U=new j,W=new y,G=new n,ae=new j,K=new M,q=new E,J=new t,Y,X;function oe(e,t,n){return J.set(0,0,-t,1).applyMatrix4(e.projectionMatrix),J.multiplyScalar(1/J.w),J.x=X/n.width,J.y=X/n.height,J.applyMatrix4(e.projectionMatrixInverse),J.multiplyScalar(1/J.w),Math.abs(Math.max(J.x,J.y))}var se=class extends b{constructor(e=new F,t=new I({color:Math.random()*0xffffff})){super(e,t),this.isLineSegments2=!0,this.type=`LineSegments2`}computeLineDistances(){let e=this.geometry,t=e.attributes.instanceStart,n=e.attributes.instanceEnd,r=new Float32Array(2*t.count);for(let e=0,i=0,a=t.count;e<a;e++,i+=2)R.fromBufferAttribute(t,e),z.fromBufferAttribute(n,e),r[i]=i===0?0:r[i-1],r[i+1]=r[i]+R.distanceTo(z);let i=e.attributes.instanceDistanceStart;if(i!==void 0&&i.count===t.count)i.data.array=r,i.data.needsUpdate=!0;else{let t=new p(r,2,1);e.setAttribute(`instanceDistanceStart`,new C(t,1,0)),e.setAttribute(`instanceDistanceEnd`,new C(t,1,1))}return this}raycast(e,t){let n=this.material.worldUnits,r=e.camera;if(r===null&&!n&&console.error(`LineSegments2: "Raycaster.camera" needs to be set in order to raycast against LineSegments2 while worldUnits is set to false.`),n===!1&&(this.material.resolution.x===0||this.material.resolution.y===0))return;let i=e.params.Line2===void 0?0:e.params.Line2.threshold||0;Y=e.ray;let a=this.matrixWorld,o=this.geometry,s=this.material,c,_;X=s.linewidth+i,o.boundingSphere===null&&o.computeBoundingSphere(),q.copy(o.boundingSphere).applyMatrix4(a),c=n?X*.5:oe(r,Math.max(r.near,q.distanceToPoint(Y.origin)),s.resolution),q.radius+=c,Y.intersectsSphere(q)!==!1&&(o.boundingBox===null&&o.computeBoundingBox(),K.copy(o.boundingBox).applyMatrix4(a),_=n?X*.5:oe(r,Math.max(r.near,K.distanceToPoint(Y.origin)),s.resolution),K.expandByScalar(_),Y.intersectsBox(K)!==!1&&(n?function(e,t){let n=e.matrixWorld,r=e.geometry,i=r.attributes.instanceStart,a=r.attributes.instanceEnd,o=Math.min(r.instanceCount,i.count);for(let r=0,s=o;r<s;r++){G.start.fromBufferAttribute(i,r),G.end.fromBufferAttribute(a,r),G.applyMatrix4(n);let o=new j,s=new j;Y.distanceSqToSegment(G.start,G.end,s,o),s.distanceTo(o)<X*.5&&t.push({point:s,pointOnLine:o,distance:Y.origin.distanceTo(s),object:e,face:null,faceIndex:r,uv:null,uv1:null})}}(this,t):function(e,t,n){let r=t.projectionMatrix,i=e.material.resolution,a=e.matrixWorld,o=e.geometry,s=o.attributes.instanceStart,c=o.attributes.instanceEnd,_=Math.min(o.instanceCount,s.count),v=-t.near;Y.at(1,H),H.w=1,H.applyMatrix4(t.matrixWorldInverse),H.applyMatrix4(r),H.multiplyScalar(1/H.w),H.x*=i.x/2,H.y*=i.y/2,H.z=0,U.copy(H),W.multiplyMatrices(t.matrixWorldInverse,a);for(let t=0,o=_;t<o;t++){if(B.fromBufferAttribute(s,t),V.fromBufferAttribute(c,t),B.w=1,V.w=1,B.applyMatrix4(W),V.applyMatrix4(W),B.z>v&&V.z>v)continue;if(B.z>v){let e=B.z-V.z,t=(B.z-v)/e;B.lerp(V,t)}else if(V.z>v){let e=V.z-B.z,t=(V.z-v)/e;V.lerp(B,t)}B.applyMatrix4(r),V.applyMatrix4(r),B.multiplyScalar(1/B.w),V.multiplyScalar(1/V.w),B.x*=i.x/2,B.y*=i.y/2,V.x*=i.x/2,V.y*=i.y/2,G.start.copy(B),G.start.z=0,G.end.copy(V),G.end.z=0;let o=G.closestPointToPointParameter(U,!0);G.at(o,ae);let _=ee.lerp(B.z,V.z,o),b=_>=-1&&_<=1,f=U.distanceTo(ae)<X*.5;if(b&&f){G.start.fromBufferAttribute(s,t),G.end.fromBufferAttribute(c,t),G.start.applyMatrix4(a),G.end.applyMatrix4(a);let r=new j,i=new j;Y.distanceSqToSegment(G.start,G.end,i,r),n.push({point:i,pointOnLine:r,distance:Y.origin.distanceTo(i),object:e,face:null,faceIndex:t,uv:null,uv1:null})}}}(this,r,t)))}onBeforeRender(e){let t=this.material.uniforms;t&&t.resolution&&(e.getViewport(L),this.material.uniforms.resolution.value.set(L.z,L.w))}},ce=class extends F{constructor(){super(),this.isLineGeometry=!0,this.type=`LineGeometry`}setPositions(e){let t=e.length-3,n=new Float32Array(2*t);for(let r=0;r<t;r+=3)n[2*r]=e[r],n[2*r+1]=e[r+1],n[2*r+2]=e[r+2],n[2*r+3]=e[r+3],n[2*r+4]=e[r+4],n[2*r+5]=e[r+5];return super.setPositions(n),this}setColors(e){let t=e.length-3,n=new Float32Array(2*t);for(let r=0;r<t;r+=3)n[2*r]=e[r],n[2*r+1]=e[r+1],n[2*r+2]=e[r+2],n[2*r+3]=e[r+3],n[2*r+4]=e[r+4],n[2*r+5]=e[r+5];return super.setColors(n),this}setFromPoints(e){let t=e.length-1,n=new Float32Array(6*t);for(let r=0;r<t;r++)n[6*r]=e[r].x,n[6*r+1]=e[r].y,n[6*r+2]=e[r].z||0,n[6*r+3]=e[r+1].x,n[6*r+4]=e[r+1].y,n[6*r+5]=e[r+1].z||0;return super.setPositions(n),this}fromLine(e){let t=e.geometry;return this.setPositions(t.attributes.position.array),this}},le=class extends se{constructor(e=new ce,t=new I({color:Math.random()*0xffffff})){super(e,t),this.isLine2=!0,this.type=`Line2`}},ue=2766160,Z=2282478,de=e=>`${e>.5?`+`:e<-.5?`−`:``}${Math.abs(e).toFixed(0)}`,et=e=>e.toLocaleString(`es-AR`,{minimumFractionDigits:2,maximumFractionDigits:2}),Q=(e,t,n)=>new j(e,t,n);function $(e,t,n){let r=new T;return r.setAttribute(`position`,new u(e,3)),new _(r,new S({color:t,transparent:!0,opacity:n}))}function tt(e,t,n,r){let i=new O(n),a=[],o=[],s=[];e.forEach((e,n)=>{if(a.push(e.x,e.arriba,t,e.x,e.abajo,t),o.push(i.r,i.g,i.b,r[0],i.r,i.g,i.b,r[1]),n){let e=n*2;s.push(e-2,e-1,e,e-1,e+1,e)}});let c=new T;return c.setAttribute(`position`,new u(a,3)),c.setAttribute(`color`,new u(o,4)),c.setIndex(s),c}function nt(e,t,n){let r=e.series.filter(e=>!t.has(e.mercado)),i=n?9:17,a=Math.max(3.2,r.length*1.15),o=Math.max(1,e.tMax-e.tMin),c=t=>((t-e.tMin)/o-.5)*i,_=r.flatMap(e=>e.puntos.map(e=>e.pb)),g=Math.min(0,..._),S=Math.max(0,..._,g+4),M=4.6/(S-g),k=e=>e*M,l=k(S),C=k(g)-.35,w=a/2,T=new d,p=[],E=[],u=e=>-a/2+(e+.5)*a/r.length,ee=n?1.3:2.1,A=[Q(-i/2-1.1,C,-w),Q(-i/2-1.1,l,-w),Q(-i/2,C,w+.75),Q(i/2,C,w+.75),Q(i/2,C,-w),Q(0,l+.85,-w)],y=[],N=[300,900,1800,3600,7200,14400,21600].find(e=>o/e<=(n?3:7))??43200;for(let t=Math.ceil(e.tMin/N)*N;t<=e.tMax;t+=N)y.push(c(t),C,-w,c(t),C,w),T.add(h(ne(t,!1),`l3d-eje`,c(t),C,w+.55));r.forEach((e,t)=>y.push(-i/2,C,u(t),i/2,C,u(t))),y.push(-i/2,C,-w,i/2,C,-w,-i/2,C,w,i/2,C,w),T.add($(y,ue,.8));let re=[-i/2,0,-w,i/2,0,-w,-i/2,0,w,i/2,0,w,-i/2,0,-w,-i/2,0,w,i/2,0,-w,i/2,0,w,-i/2,C,-w,-i/2,l,-w];T.add($(re,4609402,.55));for(let e of[S,0,g])e!==0&&Math.abs(k(e))<.45||T.add(h(`${de(e)} pb`,`l3d-eje`,-i/2-.55,k(e),-w));e.tBase!==null&&e.tBase>e.tMin&&e.tBase<e.tMax&&(T.add($([c(e.tBase),C,-w,c(e.tBase),0,-w,c(e.tBase),0,-w,c(e.tBase),0,w],Z,.7)),T.add(h(`inicio`,`l3d-inicio`,c(e.tBase),C,-w-.2)));let ie=r.map((e,t)=>({i:t,y:k(e.puntos[e.puntos.length-1].pb)})).sort((e,t)=>t.y-e.y),P=n?.66:.52,F=new Map,L=1/0;for(let e of ie)L=Math.min(e.y,L-P),F.set(e.i,L);let R=Math.max(0,C+.2-L);r.forEach((e,t)=>{let r=u(t),a=e.puntos.map(e=>({x:c(e.t),y:k(e.pb)})),o=new b(tt(a.map(e=>({x:e.x,arriba:e.y,abajo:0})),r,e.color,[.42,.03]),new x({vertexColors:!0,transparent:!0,side:2,depthWrite:!1}));T.add(o);let s=new ce;s.setPositions(a.flatMap(e=>[e.x,e.y,r]));let _=new I({color:new O(e.color).getHex(),linewidth:2.6});E.push(_),T.add(new le(s,_));let v=a[a.length-1];A.push(Q(v.x,v.y,r),Q(a[0].x,a[0].y,r),...[Math.min,Math.max].map(e=>{let t=e(...a.map(e=>e.y));return Q(a.find(e=>e.y===t)?.x??0,t,r)}));let f=new b(new D(.09,16,12),new x({color:e.color}));f.position.set(v.x,v.y,r),T.add(f);let d=(F.get(t)??v.y)+R,g=i/2+(n?.7:1.15);T.add($([v.x,v.y,r,g,d,0],new O(e.color).getHex(),.55)),T.add(h(`<i style="background:${e.color}"></i><b>${m(e.mercado)}</b> ${de(e.cambioPb)} pb`,`l3d-serie`,g,d,0)),A.push(Q(i/2+ee,d,0));let S=new b(tt(a.map(e=>({x:e.x,arriba:e.y+.3,abajo:e.y-.3})),r,e.color,[0,0]),new x({side:2,visible:!1})),M=t=>{let n=0;a.forEach((e,r)=>{Math.abs(e.x-t.x)<Math.abs(a[n].x-t.x)&&(n=r)});let i=e.puntos[n];return{texto:[e.mercado,`${ne(i.t,!1)} · marca ${te(String(i.precio))}`,`${de(i.pb)} pb desde el inicio`],punto:new j(a[n].x,a[n].y,r)}};S.userData.leer=M,T.add(S),p.push(S)});let z=Math.max(1,Math.ceil(e.hitos.length/(n?7:8)));e.hitos.forEach((t,r)=>{let i=c(t.t),a=t.mercado!==null;if(T.add($([i,C,-w,i,C,w,i,C,-w,i,l,-w],a?Z:8095912,a?.95:.55)),r%z===0||a||r===e.hitos.length-1){let e=a?`propone ${t.accion} ${t.mercado}`:t.accion===`ESPERAR`?`Espera`:t.accion;T.add(h(n&&!a&&t.consulta!==null?`<b>${t.consulta}</b>`:`${t.consulta===null?``:`<b>${t.consulta}</b> `}${m(e)}`,a?`l3d-hito entra`:`l3d-hito`,i,l+.28+r%2*.36,-w))}});for(let t of e.operados){let e=r.findIndex(e=>e.mercado===t.mercado);if(e<0)continue;let n=r[e].puntos[0];for(let i of r[e].puntos)i.t<=t.t&&(n=i);let i=new b(t.tipo===`entrada`?new f(.17,.42,4):new v(.25,.25,.25),new s({color:0xf4f7ff}));i.position.set(c(t.t),k(n.pb)+.42,u(e)),t.tipo===`entrada`&&(i.rotation.x=Math.PI),T.add(i);let a=`${t.tipo===`entrada`?`Entrada`:`Salida`} ${m(t.lado??``)} ${m(t.mercado)}`;T.add(h(a,`l3d-operado`,c(t.t),k(n.pb)+.9,u(e)))}return{grupo:T,sensibles:p,puntos:A,giro:-.3,altura:.34,alRedimensionar:(e,t)=>E.forEach(n=>n.resolution.set(e,t))}}function rt(e,t){let n=new d,r=[],a=2.15,c=1.15,f=.046,g=t?e.torres.slice(0,5):e.torres,D=t?[]:e.apartados,M=D.length?1.1:0,j=Math.max(g.length+D.length,3)*a+M,k=-j/2,C=e=>k+(g.length+e+.5)*a+M,w=-1.2,T=[Q(k-.7,4.8,w),Q(k-.3,0,1.9),Q(j/2,0,1.9),Q(j/2,0,w),Q(j/2,100*f,w)],p=[];for(let e of[w,1.3])p.push(k,0,e,j/2,0,e);for(let e=0;e<=g.length;e++)p.push(k+e*a,0,w,k+e*a,0,1.3);if(D.length){let e=k+g.length*a+M/2;p.push(e,0,w,e,0,1.3,e,0,w,e,50*f,w),n.add(h(`Fuera del ranking hoy`,`l3d-eje`,C((D.length-1)/2),1.7,0)),T.push(Q(C((D.length-1)/2),2,0))}n.add($(p,ue,.7));for(let e of[50,100])n.add($([k,e*f,w,j/2,e*f,w],4609402,.45)),n.add(h(String(e),`l3d-eje`,k-.45,e*f,w));return g.forEach((t,d)=>{let g=(e=>k+(e+.5)*a)(d),D=()=>({id:t.simbolo,texto:[`${t.simbolo} · puesto ${t.puesto}`,`Puntaje ${et(t.puntaje)} de 100`,...t.partes.map((t,n)=>`${N[n]} ${et(t)} de ${e.pesos[n]}`)]}),M=0;if(t.partes.forEach((e,i)=>{if(e<=.01)return;let a=e*f,o=new v(c,Math.max(.03,a-.045),c),d=new b(o,new s({color:re[i],emissive:new O(re[i]).multiplyScalar(t.top5?.22:.05)}));d.position.set(g,M+a/2,0),d.userData.leer=D;let m=new _(new l(o),new S({color:0xffffff,transparent:!0,opacity:.22}));m.position.copy(d.position),n.add(d,m),r.push(d),M+=a}),t.top5){let e=new b(new A(c*1.55,c*1.55),new x({color:Z,transparent:!0,opacity:.16,depthWrite:!1}));e.rotation.x=-Math.PI/2,e.position.set(g,.01,0),n.add(e)}if(t.posicion){let e=new b(new o(c*.92,.05,10,48),new x({color:0xfbb315}));e.rotation.x=Math.PI/2,e.position.set(g,.06,0),n.add(e)}n.add(h(`<b>${m(t.simbolo)}</b><span>${et(t.puntaje)}</span>`,`l3d-torre`,g,M+.42,0)),T.push(Q(g,M+(t.elegido?1.5:.85),0),Q(g,0,1.9));let j=[`#${t.puesto}`,t.posicion?`posición`:t.elegido?`elegido`:t.enviado?`enviado`:``].filter(Boolean);if(n.add(h(j.join(` · `),t.elegido||t.posicion?`l3d-pie destacado`:`l3d-pie`,g,0,1.55)),t.elegido){let e=new b(new i(.24),new x({color:Z}));e.position.set(g,M+1.15,0),n.add(e)}}),D.forEach((e,t)=>{let i=C(t),a=new b(new v(c,.16,c),new s({color:3884387}));a.position.set(i,.08,0),a.userData.leer=(()=>({id:e.simbolo,texto:[e.simbolo,`Hoy no entra al ranking`,e.motivo]})),n.add(a,h(`<b>${m(e.simbolo)}</b><span>${m(e.motivo)}</span>`,`l3d-apartado`,i,.75,0)),r.push(a)}),{grupo:n,sensibles:r,puntos:T,giro:-.24,altura:.34}}export{nt as relieve,rt as torres};