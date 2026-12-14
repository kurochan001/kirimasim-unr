module offsets(input logic clk, en);
  logic [4:3] c = 2'b00;
  byte b = 8'd1;
  always_ff @(posedge clk) begin
    if (en) c <= 2'b01;
    if (en) b <= 8'd2;
  end
endmodule
